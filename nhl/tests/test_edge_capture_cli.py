"""Exercise the actual Bash invocation with an empty offline slate."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


class EdgeCaptureCLI(unittest.TestCase):
    def test_workflow_passes_all_three_paths(self):
        root = Path(__file__).resolve().parents[2]
        workflow = (root / ".github/workflows/pulso-nhl-prospective.yml").read_text()
        step = workflow.split("      - name: Capture NHL EDGE goalie metrics for every candidate", 1)[1]
        script = textwrap.dedent(step.split("run: |", 1)[1].split("\n      - ", 1)[0])
        day = "2026-12-18"
        stamp = day + "T14:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "results/pulso/nhl" / day
            folder.mkdir(parents=True)
            (folder / "report.json").write_text(json.dumps({
                "data_kind": "source_readiness_only", "generated_at_utc": stamp, "games": []}))
            (folder / "goalie_scenarios_258.json").write_text(json.dumps({
                "kind": "nhl_goalie_conditional_scenarios_258", "as_of_utc": stamp, "games": []}))
            result = subprocess.run(
                ["bash", "-e", "-c", script], cwd=directory, capture_output=True, text=True,
                env={"PATH": os.environ["PATH"], "PYTHONPATH": str(root), "REQUESTED_DAY": day},
                timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads((folder / "goalie_edge_280.json").read_text())
            self.assertEqual(output["as_of_utc"], stamp)
            self.assertEqual(output["kind"], "nhl_edge_goalie_observations_280")
            self.assertEqual(output["official_predictions"], 0)
