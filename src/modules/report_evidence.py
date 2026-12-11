from pathlib import Path

from src.modules.evidence_retriever import FIGURE_CAPTIONS, open_evidence_index, retrieve_evidence


SECTION_SEARCHES = {
    "Factual Information": (
        "Vessel particulars, voyage, cargo, crew, bridge equipment and watchkeeping",
        "Chronology of the final approach, headings, speeds, radar contacts and collision",
        "Capsize, damage, emergency response, rescue and other consequences",
    ),
    "Analysis": (
        "Overtaking encounter, relative motion, collision avoidance manoeuvres and COLREG duties",
        "Watchkeeping, lookout, distraction, fatigue, alcohol, alarms and bridge procedures",
        "Collision dynamics, capsize, flooding, survivability and contributing conditions",
    ),
}


class ReportEvidence:
    def __init__(self, vessel_names):
        self.case = " and ".join(vessel_names)
        self.collections = open_evidence_index()
        self.figure_dir = Path(__file__).resolve().parents[2] / "in/fig"

    def retrieve(self, section):
        topics = SECTION_SEARCHES.get(section)
        collections = self.collections if topics else {
            name: collection for name, collection in self.collections.items()
            if name == "pdf_documents"
        }
        if not collections:
            return [], {}

        hits = {}
        figures = {}
        for topic in topics or (section,):
            query = f"{self.case}. {section}. {topic}"
            results = retrieve_evidence(
                query, K=7, tau=0.57, beta=0.4,
                role_guided_regulations=section == "Analysis", collections=collections,
            )
            for item in results:
                key = (item["collection"], item["document_id"])
                if item["collection"] == FIGURE_CAPTIONS:
                    indexed_path = item["metadata"].get("path_to_fig", "")
                    filename = Path(indexed_path).name
                    if not filename or not (self.figure_dir / filename).is_file():
                        continue
                    figures[filename] = {
                        "path_to_fig": f"in/fig/{filename}",
                        "description": item["text"],
                    }
                hits.setdefault(key, item)
        return list(hits.values()), figures
