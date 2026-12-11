"""Generate the demo report's sections from retrieved evidence and replay context."""

from operator import add
import os
from typing import Annotated
from uuid import uuid4

from langchain.agents import AgentState, create_agent
from langchain.messages import AIMessage
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from src.modules.demo_assets import format_figures_for_prompt


SECTION_EDGES = (
    (START, "Factual Information"),
    ("Factual Information", "Analysis"),
    ("Factual Information", "Action Taken"),
    ("Analysis", "Conclusions"),
    ("Conclusions", "Recommendations"),
    ("Recommendations", "Synopsis"),
    ("Recommendations", "Glossary of Abbreviations and Acronyms"),
    ("Synopsis", END),
    ("Glossary of Abbreviations and Acronyms", END),
)
CONTEXT_SECTIONS = {
    "Factual Information": (),
    "Analysis": ("Factual Information",),
    "Action Taken": ("Factual Information",),
    "Conclusions": ("Factual Information", "Analysis"),
    "Recommendations": ("Analysis", "Conclusions"),
}


def merge_section_figures(left: dict, right: dict) -> dict:
    return {**left, **right}


class ReportState(AgentState):
    agent_outputs: Annotated[list[dict[str, str]], add]
    selected_figures: Annotated[dict, merge_section_figures]


class ReportSection:
    def __init__(self, name, template, retrieve_section, model):
        self.name = name
        self.template = template
        self.retrieve_section = retrieve_section
        self.sources = []
        self.records = []
        self.agent = create_agent(
            model=model,
            checkpointer=InMemorySaver(),
            system_prompt="You are a helpful assistant specialized in maritime data.",
        )
        self.config = {"configurable": {"thread_id": str(uuid4())}}

    def __call__(self, state: ReportState):
        evidence, figures = self.retrieve_section(self.name)
        context = self.format_evidence(evidence)
        outputs = state.get("agent_outputs", [])
        if self.name in CONTEXT_SECTIONS:
            outputs = [entry for entry in outputs if entry["agent"] in CONTEXT_SECTIONS[self.name]]
        _, descriptions = format_figures_for_prompt(figures)
        prompt = self.template.format(
            context=context,
            previous_outputs=outputs,
            descriptions=descriptions,
            report_style="Professional Maritime",
            narrations="",
            testimonials="",
        )
        response = self.agent.invoke({"messages": [("user", prompt)]}, config=self.config)
        content = response["messages"][-1].content
        return {
            "messages": [AIMessage(content=content, name=self.name)],
            "agent_outputs": [{"agent": self.name, "content": content}],
            "selected_figures": {self.name: figures} if figures else {},
        }

    def format_evidence(self, evidence):
        context = []
        for number, item in enumerate(evidence, 1):
            metadata = item["metadata"]
            source = metadata.get("source") or item["collection"]
            details = [source, item["document_id"]]
            for key in ("source_type", "evidence_kind", "speaker", "timestamp_start", "timestamp_end"):
                if metadata.get(key):
                    details.append(str(metadata[key]))
            if metadata.get("timestamp") and not metadata.get("timestamp_start"):
                details.append(str(metadata["timestamp"]))
            context.append(f"[{number}] {' | '.join(details)}\n{item['text']}")
            self.sources.append(source)
            self.records.append(item["text"])
        return "\n\n".join(context)


def build_report_graph(prompts, retrieve_section):
    model = ChatOllama(
        model="llama3.1:8b",
        base_url=os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434",
        temperature=0,
    )
    builder = StateGraph(ReportState)
    sections = []
    for entry in prompts.values():
        name = entry["name"]
        if name == "Annex A":
            continue
        section = ReportSection(name, "\n".join(entry["template"]), retrieve_section, model)
        builder.add_node(name, section)
        sections.append(section)
    for source, target in SECTION_EDGES:
        builder.add_edge(source, target)
    return builder.compile(), sections
