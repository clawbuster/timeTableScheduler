"""Build a submission ZIP from the prototype, examples, reports and optional live notes."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
ROOT_FILES = (".env.example", ".gitignore", "main.py", "package_submission.py", "requirements.txt", "README.md")
ARTIFACTS = ("examples/timetable.pdf", "examples/timetable.png", "examples/expected.json",
             "docs/Technical_Report.pdf", "docs/Technical_Report.docx", "docs/offline_demo.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT.parent / "Student_Agenda_Submission.zip")
    target = parser.parse_args().output
    paths = [ROOT / name for name in (*ROOT_FILES, *ARTIFACTS)]
    paths += sorted((ROOT / "agenda").glob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    paths.extend(ROOT / "agenda" / "static" / name for name in ("index.html", "style.css", "app.js"))
    evidence = ROOT / "docs/live_results.txt"
    if evidence.is_file():
        paths.append(evidence)
    for path in paths:
        if not path.is_file():
            parser.error(f"Missing project file: {path.relative_to(ROOT)}")
    if target.exists():
        parser.error("That output already exists. Supply a new ZIP filename.")
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path, "StudentAgenda/" + path.relative_to(ROOT).as_posix())
    print(f"Created {target.resolve()} ({len(paths)} files)")


if __name__ == "__main__":
    main()
