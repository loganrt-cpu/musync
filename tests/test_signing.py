"""What SignPath asks for before it signs a release."""

import re
import sys
from pathlib import Path
from xml.etree import ElementTree

from musync import __version__

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

from add_licenses import release_notes  # noqa: E402

README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_it_signs_our_files_and_only_this_version():
    """It compares names and versions exactly, with the spaces Inno Setup puts after them."""
    config = ElementTree.parse(ROOT / "packaging/signpath.xml")
    files = {
        file.get("path"): (file.get("product-name"), file.get("product-version"))
        for file in config.iter("{http://signpath.io/artifact-configuration/v1}include")
    }
    assert files.pop("Musync.exe") == ("Musync", "${version}")
    for path, (name, version) in files.items():
        example = "9" * int(path.removesuffix("/*.exe"))
        assert name == "Musync".ljust(60)
        assert version.replace("${version}", example) == example.ljust(50)
    assert f"{len(__version__)}/*.exe" in files


def test_our_pages_have_its_policy():
    policy = re.search(r"^## Code signing policy\n(.+?)^## ", README, re.M | re.S)[1]
    assert (
        "Free code signing provided by [SignPath.io](https://about.signpath.io), "
        "certificate by [SignPath Foundation](https://signpath.org)."
    ) in " ".join(policy.split())
    for needed in ("**Committers and reviewers**: [", "**Approvers**: [", "(PRIVACY.md)"):
        assert needed in policy
    assert "/README.md#code-signing-policy)" in release_notes("1.2.3", "")


def test_the_release_page_links_to_real_files():
    links = re.findall(r"/blob/v1\.2\.3/([^)#]+)", release_notes("1.2.3", ""))
    assert len(links) == 5 and all((ROOT / link).is_file() for link in links)
