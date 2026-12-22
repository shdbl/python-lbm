"""Assemble and check the local Windows distribution after wheel and HTML builds."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
out = root / "dist" / "windows" / "python-lbm-Windows"
manual = out / "manual"
if not (manual / "index.html").is_file():
    raise SystemExit("Build the user manual first")
for stale_preview in manual.glob("index-preview-*.html"):
    stale_preview.unlink()
files = [Path("install.cmd")]
copy2(root / "packaging" / files[0], out)
for filename in ("LICENSE", "THIRD_PARTY_NOTICES.txt"):
    copy2(root / filename, out)
    files.append(Path(filename))
for tag in ("cp39", "cp310", "cp311", "cp312"):
    name = Path(f"python_lbm-0.1.1-{tag}-{tag}-win_amd64.whl")
    source = root / "dist" / "python_lbm" / name
    with ZipFile(source) as wheel:
        members = wheel.namelist()
        assert wheel.testzip() is None
        assert f"python_lbm/_core.{tag}-win_amd64.pyd" in members
        assert "python_lbm/experiment.schema.json" in members
        assert any(x.endswith("/LICENSE") for x in members)
        assert any(x.endswith("THIRD_PARTY_NOTICES.txt") for x in members)
        assert all(x.startswith(("python_lbm/", "python_lbm-0.1.1.dist-info/")) for x in members)
        assert not any(x.endswith((".grd", ".nc", ".mat", ".pyc")) for x in members)
    copy2(source, out)
    files.append(name)
data_wheel = Path("python_lbm_data-0.1.1-py3-none-any.whl")
data_wheel_source = root / "dist" / "python_lbm" / data_wheel
with ZipFile(data_wheel_source) as wheel:
    members = wheel.namelist()
    assert wheel.testzip() is None
    assert "python_lbm_data/__init__.py" in members
    assert any(x.endswith("/LICENSE") for x in members)
    for item in ("ncep.clim.y58-97.t42.grd", "ncep.clim.y58-97.ps.t42.grd", "grz.t42",
                 "provenance.json", "comparison.json", "README.md"):
        assert f"python_lbm_data/data/{item}" in members
    assert all(x.startswith(("python_lbm_data/", "python_lbm_data-0.1.1.dist-info/")) for x in members)
copy2(data_wheel_source, out)
files.append(data_wheel)
# The bundled climatology is independently generated from public NOAA data.
# Match the provenance hashes before publishing so original LBM data cannot
# accidentally replace the reconstructed files.
data_dir = root / "packaging" / "data"
provenance = json.loads((data_dir / "provenance.json").read_text(encoding="utf8"))
comparison = json.loads((data_dir / "comparison.json").read_text(encoding="utf8"))
expected_names = {"ncep.clim.y58-97.t42.grd", "ncep.clim.y58-97.ps.t42.grd", "grz.t42"}
assert {item["file"] for item in provenance["outputs"]} == expected_names
(out / "data").mkdir(exist_ok=True)
for entry in provenance["outputs"]:
    source = data_dir / entry["file"]
    assert source.stat().st_size == entry["bytes"]
    assert sha256(source.read_bytes()).hexdigest() == entry["sha256"]
    reference = comparison["files"][entry["file"]]
    assert reference["reconstructed_sha256"] == entry["sha256"]
    assert reference["original_sha256"] != entry["sha256"]
    name = Path("data") / entry["file"]
    copy2(source, out / name)
    files.append(name)
for filename in ("README.md", "provenance.json", "comparison.json"):
    name = Path("data") / filename
    copy2(data_dir / filename, out / name)
    files.append(name)
name = Path("data") / "build_example_data.py"
copy2(root / "tools" / name.name, out / name)
files.append(name)
for example in ("winter.py", "first_map.py", "experiments.py", "backgrounds.py", "climate.py", "forcings.py", "stages.py", "manage.py"):
    name = Path("examples") / example
    (out / name).parent.mkdir(exist_ok=True)
    data = (root / "docs/tutorials" / name).read_bytes().replace(b"\r\n", b"\n")
    compile(data, name.name, "exec")
    (out / name).write_bytes(data)
    files.append(name)
for script, page in (("replay", "tutorials/from-zero-lbm"), ("quickstart", "getting-started/quickstart")):
    text = (root / f"docs/{page}.md").read_text(encoding="utf8")
    if script == "replay":
        text = text.split("(replay-day1)=", 1)[1]
    code = text.split("```python\n", 1)[1].split("```", 1)[0]
    compile(code, script, "exec")
    name = Path(script + ".py")
    (out / name).write_text(code, encoding="utf8")
    files.append(name)
files.extend(sorted(p.relative_to(out) for p in manual.rglob("*")
                    if p.is_file() and not p.match("index-preview-*.html")
                    and ".doctrees" not in p.parts and p.name != ".buildinfo"))
(out / "SHA256SUMS.txt").write_text("".join(
    f"{sha256((out / name).read_bytes()).hexdigest()}  {name.as_posix()}\n"
    for name in files), encoding="utf8")
archive = out.parent / "python-lbm-0.1.1-Windows-x64.zip"
with ZipFile(archive, "w", ZIP_DEFLATED) as target:
    for name in files + [Path("SHA256SUMS.txt")]:
        target.write(out / name, "python-lbm-Windows/" + name.as_posix())
with ZipFile(archive) as target:
    assert target.testzip() is None
print(archive, archive.stat().st_size, "bytes")
