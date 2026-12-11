import base64
import csv
import datetime
from src.modules.demo_assets import tmpl
from src.modules.report_sections import build_report_graph
from src.modules.report_evidence import ReportEvidence
from copy import deepcopy
from pathlib import Path
from html import escape
from collections import Counter
from math import hypot, log
from queue import Empty, SimpleQueue
import re

import os
from nicegui import ui, run, app
import json

REPORT_TEMPLATE = {
    "user_name": "Your name here",
    "accident_date": "",
    "report_date": datetime.date.today(),
    "report_number": datetime.date.today().strftime('%m/ %Y'),
    "results": [],
    "sources": [],
    "records": [],
    "vessels": [
        {
            "name": "Scot Carrier",
            "flag": "UK",
            "classification_society": "Lloyd's Register",
            "imo_number": "9841782",
            "type": "General cargo",
            "registered_owner": "Scot Carrier Shipping Ltd",
            "manager": "Intrada Ships Management Ltd",
            "construction": "Steel",
            "year_of_build": 2018,
            "length_overall": "89.98m",
            "breadth": "15.20m",
            "gross_tonnage": 3450,
            "deadweight": 4789,
            "minimum_safe_manning": 6,
            "authorised_cargo": "General",
            "voyage": {
                "port_of_departure": "Salacriya, Latvia",
                "planned_port_of_destination": "Montrose, Scotland",
                "type_of_voyage": "International",
                "cargo_information": "Timber",
                "draught": "5.10m forward, 5.3m aft",
                "manning": 8
            }
        },
        {
            "name": "Karin Høj",
            "flag": "Denmark (DIS')",
            "classification_society": "Not applicable",
            "imo_number": "8685844",
            "type": "Split hopper barge",
            "registered_owner": "Rederiet Høj A/S",
            "manager": "Rederiet Høj A/S",
            "construction": "Steel",
            "year_of_build": 1977,
            "length_overall": "55.06m",
            "breadth": "9.20m",
            "gross_tonnage": 408,
            "deadweight": 492,
            "minimum_safe_manning": 4,
            "authorised_cargo": "Bulk",
            "voyage": {
                "port_of_departure": "Södertälje, Sweden",
                "planned_port_of_destination": "Nykøbing Falster, Denmark",
                "type_of_voyage": "International",
                "cargo_information": "Ballast",
                "draught": "1.7m (estimated)",
                "manning": 2
            }
        }
    ]
}

# Incident-level particulars supplied by the existing demo cover. The cover
# establishes a total, but does not attribute individual deaths to a vessel.
CASE_OUTCOME = {"fatalities": 2, "source": "Demo case cover (assets/template.md)"}


def case_facts(vessels):
    return {
        "incident": CASE_OUTCOME,
        "vessels": {
            vessel["name"]: {
                "imo": vessel["imo_number"],
                "crew": vessel["voyage"]["manning"],
                "cargo": vessel["voyage"]["cargo_information"],
                "source": "Demo ship and voyage particulars",
            } for vessel in vessels
        },
    }


_COUNT = r"(?:\d+|no|zero|one|two|three|four|five|six|seven|eight|nine|ten)"
_CREW = re.compile(
    rf"(\b(?:had|has|with|carried|manned by)\s+){_COUNT}"
    r"(?=\s+(?:crew(?:\s+members)?|people on board)\b)", re.I,
)
_CREW_FIELD = re.compile(rf"(crew composition:\**\s*number\s*[-:]\s*){_COUNT}\b", re.I)
_NO_DEATHS = re.compile(
    r"\b(?:no|zero|0)\s+(?:reported\s+)?(?:fatalities|deaths|loss of life)"
    r"|\b(?:no one|nobody) (?:was killed|died)\b", re.I,
)


def reconcile_case_facts(content, facts):
    """Correct explicit casualty and vessel-particular claims in generated prose."""
    vessels = facts["vessels"]
    deaths = facts["incident"]["fatalities"]
    heading_vessel = None
    checked = []
    for line in content.split("\n"):
        if line.startswith("#"):
            heading_vessel = next((name for name in vessels if name in line), None)
        if line.startswith(("#", "|", "<", "![")) or not line.strip():
            checked.append(line)
            continue
        parts = re.split(r"(?<=[.!?])(?=\s+)", line)
        for i, sentence in enumerate(parts):
            names = [name for name in vessels if name.casefold() in sentence.casefold()]
            if deaths and not names and not heading_vessel and _NO_DEATHS.search(sentence):
                # Do not retain an unsupported injury claim alongside the correction.
                parts[i] = f" The collision resulted in {deaths} fatalities."
                continue
            sentence = re.sub(
                rf"(\b(?:collision|accident|incident) resulted in ){_COUNT}(?= (?:fatalities|deaths)\b)",
                lambda m: m[1] + str(deaths), sentence, flags=re.I,
            )
            owner = names[0] if len(names) == 1 else heading_vessel if not names else None
            if owner:
                vessel = vessels[owner]
                sentence = _CREW.sub(lambda m: m[1] + str(vessel["crew"]), sentence)
                sentence = _CREW_FIELD.sub(lambda m: m[1] + str(vessel["crew"]), sentence)
                sentence = re.sub(r"\bIMO(?: number)?\s+(?:not provided|unknown|\d{7})\b",
                                  "IMO " + vessel["imo"], sentence, flags=re.I)
                for other in vessels.values():
                    cargo = other["cargo"]
                    if cargo != vessel["cargo"]:
                        sentence = re.sub(
                            rf"\b(?:also )?carrying {re.escape(cargo)}\b",
                            "sailing in ballast" if vessel["cargo"] == "Ballast"
                            else "carrying " + vessel["cargo"].lower(), sentence, flags=re.I)
            parts[i] = sentence
        checked.append("".join(parts).lstrip() if parts[0].startswith(" The collision resulted")
                       else "".join(parts))
    return "\n".join(checked)


_IMAGE_LINK = re.compile(r"!\[([^\]\n]*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
_COMMON_WORDS = set("""
    a an the of at and or to in on as by for from with is are was were has had that this
    it its both two shows showing shown view image figure photograph photo diagram
    vessel vessels ship ships scot scott carrier karin høj hoj
""".split())


def place_section_figures(content, candidates, numbers):
    """Keep authored inline references and match unanchored captions to section prose."""
    # A model often writes several distinct figure claims as one Markdown list.
    paragraphs = re.split(r"\n\s*\n|\n(?=(?:[-*+] |\d+[.)] |\[\d+\] ))", content)
    references = {}
    captions = {name: (meta.get("description") or "").strip()
                for name, meta in candidates.items()}

    for index, paragraph in enumerate(paragraphs):
        def collect(match):
            filename = Path(match[2].strip("<>")).name
            if filename not in candidates:
                return match[0]
            references.setdefault(filename, []).append(index)
            if not captions[filename]:
                captions[filename] = match[1].strip()
            return ""
        paragraphs[index] = _IMAGE_LINK.sub(collect, paragraph).strip()

    def terms(text):
        return set(re.findall(r"[^\W_]+", text.casefold())) - _COMMON_WORDS

    prose = {i: terms(paragraph) for i, paragraph in enumerate(paragraphs)
             if paragraph and not paragraph.startswith(("#", "|", "<", "```", "!["))}
    prose = {i: words for i, words in prose.items() if not re.match(r"^\[\d+\]", paragraphs[i])}
    frequencies = Counter(word for words in prose.values() for word in words)
    placements = {}
    for filename, caption in captions.items():
        anchors = references.get(filename, [])
        index = next((i for i in anchors if i in prose), None)
        if index is None:
            words = terms(caption)
            best_score = 0
            for i, paragraph_words in prose.items():
                shared = words & paragraph_words
                if len(shared) < 2:
                    continue
                score = sum(1 + log((1 + len(prose)) / (1 + frequencies[w]))
                            for w in shared) / max(1, len(paragraph_words)) ** 0.5
                if score > best_score:
                    index, best_score = i, score
        if index is None and anchors:
            index = anchors[0]  # Preserve an explicitly selected standalone image.
        if index is not None:
            placements.setdefault(index, []).append(filename)

    for index in sorted(placements):
        blocks = []
        citations = []
        for filename in placements[index]:
            first_use = filename not in numbers
            number = numbers.setdefault(filename, len(numbers) + 1)
            citations.append(f"[Figure {number}](#report-figure-{number})")
            if first_use:
                path = escape(candidates[filename]["path_to_fig"], quote=True)
                caption = escape(captions[filename])
                blocks.append(
                    f'<figure id="report-figure-{number}" style="break-inside: avoid">'
                    f'<img src="{path}" alt="{caption}" style="max-height: 15cm">'
                    f'<figcaption>Figure {number}. {caption}</figcaption></figure>'
                )
        reference = ", ".join(citations)
        placeholder = r"\(\s*fig(?:ure)?\.?\s*[?#]?\s*\)"
        if re.search(placeholder, paragraphs[index], re.I):
            paragraphs[index] = re.sub(placeholder, f"({reference})", paragraphs[index], flags=re.I)
        else:
            paragraphs[index] += f" (See {reference}.)"
        # Bibliography entries that contained the same Markdown image keep its ID.
        for filename, citation in zip(placements[index], citations):
            for anchor in references.get(filename, []):
                if anchor != index and re.fullmatch(r"\[\d+\]\s*Figure", paragraphs[anchor], re.I):
                    paragraphs[anchor] = re.sub(r"Figure$", citation, paragraphs[anchor], flags=re.I)
        paragraphs[index] = "\n\n".join(filter(None, [paragraphs[index], *blocks]))
    # Remove empty parenthetical markers when there is no supported figure match.
    return re.sub(r" \(fig(?:ure)?\.?\s*[?#]?\s*\)", "",
                  "\n\n".join(filter(None, paragraphs)), flags=re.I)


def replay_timeline(directory):
    """Use paired observations only; never interpolate a turn or a contact time."""
    files = ("Scott_Carrier_output.csv", "Karin_Hoj_output.csv")
    tracks = []
    for filename in files:
        with (directory / filename).open(encoding="utf-8-sig", newline="") as stream:
            tracks.append({datetime.datetime.fromisoformat(row["timestamp"]): row
                           for row in csv.DictReader(stream)})
    times = sorted(tracks[0].keys() & tracks[1].keys())
    approach = next((i for i, t in enumerate(times)
                     if all(track[t]["voyage_phase"] == "final approach" for track in tracks)), None)
    if approach is None:
        return ""
    contact = next((i for i in range(approach, len(times))
                    if all(track[times[i]]["collision"].lower() == "true" for track in tracks)), None)
    last = contact if contact is not None else len(times) - 1
    indices = sorted({max(0, approach - 1), approach, (approach + last) // 2, last})
    lines = []
    for i in indices:
        t = times[i]
        a, b = (track[t] for track in tracks)
        distance = hypot(float(a["x"]) - float(b["x"]), float(a["y"]) - float(b["y"]))
        positions = [f'{r["vessel"]} {float(r["heading_deg_true"]):.1f}° true at '
                     f'{float(r["speed_knots"]):.1f} kn' for r in (a, b)]
        flag = " Both logs first flag modeled hull contact." if i == contact else ""
        lines.append(f'- {t.isoformat()}: {", ".join(positions)}. '
                     f'Separation between logged positions: {distance:.0f} m.{flag}')
    return "\n".join(lines)


def replay_illustration(video):
    """Embed a single overview without assigning the video frame a scenario time."""
    if not video.is_file():
        return ""
    import cv2

    capture = cv2.VideoCapture(str(video))
    try:
        ok, frame = capture.read()
        if not ok:
            return ""
        ok, jpeg = cv2.imencode(".jpg", frame)
        if not ok:
            return ""
        encoded = base64.b64encode(jpeg).decode("ascii")
    finally:
        capture.release()
    caption = (f"Route overview from {escape(video.name)}, frame 1. "
               "The video has no verified alignment with the logged event times.")
    return {"path_to_fig": f"data:image/jpeg;base64,{encoded}", "description": caption}


def run_investigation(events, checkpoint):
    if checkpoint:
        finish_report(*checkpoint, events)
        return
    data = deepcopy(REPORT_TEMPLATE)
    with open("assets/prompt_templates.json", encoding="utf-8") as file:
        prompts = json.load(file)
    facts = case_facts(data["vessels"])
    # The section writer uses str.format, so keep literal braces out of its template.
    particulars = "\n".join(
        f"{name}: IMO {v['imo']}, {v['crew']} on board, voyage cargo {v['cargo']}."
        for name, v in facts["vessels"].items()
    )
    for prompt in prompts.values():
        prompt["template"].append(
            f"Shared demo case particulars: {facts['incident']['fatalities']} fatalities "
            f"(source: {facts['incident']['source']}). Ship and voyage particulars:\n{particulars}\n"
            "Use these values whenever relevant. Keep vessel identities distinct. "
            "Distinguish replay timestamps from observed event times. Report unresolved "
            "details as unknown. Do not infer causes, injuries, or deadlines from missing evidence."
        )
    evidence = ReportEvidence([vessel["name"] for vessel in data["vessels"]])
    directory = Path(os.getenv("DEMO_REPLAY_DIR", "out/sim"))
    timeline = replay_timeline(directory)
    source = "Scott_Carrier_output.csv and Karin_Hoj_output.csv"
    replay_item = {
        "collection": "simulation", "document_id": "paired-final-approach",
        "metadata": {"source": source, "source_type": "modeled vessel trajectories"},
        "text": "Paired replay samples in chronological order. Changes between samples "
                "do not establish the exact time of a maneuver or the crew's awareness.\n" + timeline,
    }

    def retrieve_section(section):
        hits, figures = evidence.retrieve(section)
        if timeline and section in {"Factual Information", "Analysis"}:
            hits = [replay_item, *hits]
        return hits, figures

    if timeline:
        data["replay_summary"] = (
            "### Simulator reconstruction\n\nPaired samples from " + source + ":\n\n"
            + timeline
        )
        data["replay_image"] = replay_illustration(directory / "catalyzer_accident_video.mp4")
    graph, agents = build_report_graph(prompts, retrieve_section)
    names = [agent.name for agent in agents]
    edges = [(edge.source, edge.target) for edge in graph.get_graph().edges]
    events.put(("graph", edges))
    inputs = {
        "messages": [("user", "Generate the full report.")],
    }
    for mode, event in graph.stream(inputs, stream_mode=["debug", "values"]):
        if mode == "values":
            state = event
        elif event["type"] in ("task", "task_result"):
            task = event["payload"]
            status = "Working" if event["type"] == "task" else "Complete"
            events.put((task["name"], "Failed" if task.get("error") else status))
    for agent in agents:
        data["sources"].extend(agent.sources)
        data["records"].extend(agent.records)
    checkpoint.extend([data, names, state])
    finish_report(*checkpoint, events)


def render_demo_pdf(source, destination):
    import markdown
    from weasyprint import HTML

    # A standalone marker lets Python-Markdown build links to real heading IDs.
    source, count = re.subn(
        r'<div class="toc-container">\s*<h2>Contents</h2>\s*\[TOC\]\s*</div>',
        "[TOC]", source, count=1,
    )
    if not count and "[TOC]" not in source.splitlines():
        raise ValueError("The report template has no standalone contents marker.")
    body = markdown.markdown(source, extensions=["extra", "toc"], extension_configs={
        "toc": {"title": "Contents", "toc_depth": "1-3"},
    })
    css = """
        @page { size: A4; margin: 2.5cm;
                @bottom-center { content: counter(page); } }
        body { font: 12pt/1.5 "Times New Roman", serif; }
        p, li { text-align: justify; hyphens: auto; }
        h1 { break-before: page; font-size: 16pt; border-bottom: 2pt solid;
             padding-bottom: 5px; margin-top: 1cm; text-transform: uppercase; }
        h1:first-of-type { break-before: auto; }
        blockquote { margin: 20px 40px; font-style: italic; }
        table { width: 100%; border-collapse: collapse; margin-bottom: 30px; }
        thead { display: none; }
        td { border: 1px solid black; padding: 12px; text-align: center;
             font-weight: bold; background: #fcfcfc; }
        .page-break { break-after: page; }
        img { display: block; margin: 1cm auto; max-width: 90%; height: auto; }
        .toctitle { font-size: 18pt; font-weight: bold; }
        .toc ul { list-style: none; margin: 0; padding-left: 1em; }
        .toc > ul { padding: 0; }
        .toc li { text-align: left; font-size: 10pt; line-height: 1.4; }
        .toc a { display: block; color: inherit; text-decoration: none; }
        .toc a::after { content: leader('.') target-counter(attr(href), page); }
    """
    HTML(string=f'<html><head><style>{css}</style></head><body>{body}</body></html>',
         base_url=str(Path.cwd()) + "/").write_pdf(destination)


def finish_report(draft, names, state, events):
    data = dict(draft, results=[])
    facts = case_facts(data["vessels"])
    events.put(("Place figures", "Working"))
    numbers = {}
    for result in sorted(state["agent_outputs"], key=lambda item: names.index(item["agent"])):
        section = result["agent"]
        result = dict(result, content=reconcile_case_facts(result["content"], facts))
        candidates = state.get("selected_figures", {}).get(section, {})
        if section == "Factual Information" and data.get("replay_summary"):
            summary = data["replay_summary"]
            if data.get("replay_image"):
                filename = "replay-route-overview.jpg"
                candidates = {filename: data["replay_image"], **candidates}
                summary += f"\n\nThe replay overview shows the modeled routes (figure ). ![Route overview]({filename})"
            result = dict(result, content=summary + "\n\n" + result["content"])
        if candidates:
            result = dict(result, content=place_section_figures(
                result["content"], candidates, numbers
            ))
        data["results"].append(result)
    events.put(("Place figures", "Complete"))
    events.put(("Generate PDF", "Working"))
    source = tmpl.render(data)
    Path("out/final_report.md").write_text(source, encoding="utf-8")
    render_demo_pdf(source, "out/final_report.pdf")
    events.put(("Generate PDF", "Complete"))


# Expose the 'out' directory so the browser can access the generated PDF
if os.path.exists('out'):
    app.add_static_files('/out', 'out')

@ui.page('/report')
async def report_view_page():
    client = ui.context.client
    await client.connected()
    
    view_container = ui.column().classes('w-full h-screen items-center justify-center p-6 bg-gray-50')

    events = SimpleQueue()
    checkpoint = []
    statuses = {}
    stages = {"Place figures", "Generate PDF"}
    with view_container, ui.column().classes("w-full max-w-2xl items-center gap-3"):
        ui.spinner("dots", size="lg", color="primary")
        ui.icon("picture_as_pdf", size="48px").classes("text-gray-400 animate-pulse")
        ui.label("Running Investigation & Generating Report…").classes("text-xl font-semibold")
        heading = ui.label("Preparing investigation…").props('aria-live="polite"')
        with ui.row().classes("w-full items-center gap-3"):
            progress = ui.linear_progress(value=0).classes("flex-1")
            percentage = ui.label("0%").classes("tabular-nums")
        with ui.card().classes("w-full bg-white shadow-md rounded-2xl p-8 gap-5 animate-pulse"):
            for width in ("w-1/2", "w-full", "w-full", "w-3/4"):
                ui.element("div").classes(f"{width} h-4 bg-gray-100 rounded")
            ui.element("div").classes("w-full h-40 bg-gray-100 rounded-xl")
            ui.element("div").classes("w-5/6 h-4 bg-gray-100 rounded")

    def refresh_progress():
        changed = False
        while True:
            try:
                node, value = events.get_nowait()
            except Empty:
                break
            if node == "graph":
                stages.update(n for edge in value for n in edge if n not in {"__start__", "__end__"})
            else:
                statuses[node] = value
            changed = True
        if not changed:
            return
        active = [name for name, status in statuses.items() if name in stages and status == "Working"]
        failed = [name for name, status in statuses.items() if name in stages and status == "Failed"]
        if active:
            heading.set_text("Working on " + ", ".join(active))
        elif failed:
            heading.set_text("Stopped at " + ", ".join(failed))
        else:
            heading.set_text("Report ready" if statuses.get("Generate PDF") == "Complete"
                             else "Preparing the next stage…")
        fraction = sum(statuses.get(name) == "Complete" for name in stages) / len(stages)
        progress.set_value(fraction)
        percentage.set_text(f"{fraction:.0%}")

    async def show_pdf_viewer():
        client = ui.context.client
        
        # Guard against disconnected or deleted client sessions
        # if not client.has_socket:
        #     return

        try:
            with client:
                view_container.clear()
                pdf_path = 'out/final_report.pdf'
                with view_container:
                    with ui.row().classes('w-full justify-between items-center mb-4 max-w-5xl'):
                        ui.label('Investigation Report').classes('text-2xl font-bold text-gray-900')
                        ui.button('Refresh / Re-run', on_click=lambda: ui.navigate.reload(), icon='refresh').props('flat color=blue')

                    if os.path.exists(pdf_path):
                        ui.button('Download PDF', icon='download', on_click=lambda: ui.download(pdf_path)).props('flat')
                        ui.html(
                            '<iframe src="/out/final_report.pdf#toolbar=0" '
                            'style="width:100%; height:850px; border:none; border-radius:12px;"></iframe>',
                            sanitize=False,
                        ).classes(
                            'w-full max-w-5xl shadow-xl bg-white '
                            'border border-gray-200 rounded-xl overflow-hidden'
                        )
                    else:



                        with ui.card().classes('p-6 bg-white shadow rounded-xl'):
                            ui.label('Error: final_report.pdf could not be found in the output directory.').classes('text-red-500 font-medium')
        except Exception as e:
            print(f"Skipped updating view: client disconnected ({e})")

    async def execute():
        timer = ui.timer(0.5, refresh_progress)
        try:
            await run.io_bound(run_investigation, events, checkpoint)
        except Exception as ex:
            refresh_progress()
            for node, status in list(statuses.items()):
                if status == "Working":
                    events.put((node, "Failed"))
            refresh_progress()
            with client, view_container:
                issue = ui.label(f"Investigation failed: {ex}").classes("text-red-500")
                if checkpoint:
                    async def retry():
                        button.delete()
                        issue.delete()
                        await execute()
                    button = ui.button("Retry from completed sections", on_click=retry)
            return
        finally:
            timer.deactivate()
        refresh_progress()
        await show_pdf_viewer()

    await execute()


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(show=False, reload=False)
