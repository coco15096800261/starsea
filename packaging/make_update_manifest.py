#!/usr/bin/env python3
"""Compose the Tauri updater manifest (latest.json) from staged release artifacts.

Run by the release CI job after all platform builds are staged in one directory:

    python3 make_update_manifest.py --version 0.1.2 --base-url \
        https://starsea.qingteng.xin/releases --dist dist/ --out dist/latest.json

    # or, for assets sitting on a GitHub release:
    python3 make_update_manifest.py --version 0.1.2 --tag v0.1.2 \
        --repo coco15096800261/starsea --dist dist/ --out dist/latest.json

Looks for the updater artifacts by their STABLE names (the same names release.yml
uploads):

    Starsea-macos-arm64.app.tar.gz(.sig)   -> platforms["darwin-aarch64"]
    Starsea-macos-x64.app.tar.gz(.sig)     -> platforms["darwin-x86_64"]
    Starsea-windows-setup.exe(.sig)        -> platforms["windows-x86_64"]

With --base-url the assets are looked up by name under that URL (self-hosted); with
--repo/--tag they resolve to the TAG-pinned GitHub download path
(releases/download/<tag>/<asset>). Never at `latest/` — a manifest must reference
exactly the artifacts it shipped with, or a half-published release would mix versions. Platforms whose artifact or .sig is
missing are SKIPPED with a warning (e.g. a mac-only hotfix release), so shipped apps
on other platforms simply see no update rather than a broken one.

The desktop app fetches it from the single endpoint compiled into its
tauri.conf.json `plugins.updater.endpoints`.
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import sys

# stable asset name -> Tauri platform key
ARTIFACTS = {
    "Starsea-macos-arm64.app.tar.gz": "darwin-aarch64",
    "Starsea-macos-x64.app.tar.gz": "darwin-x86_64",
    "Starsea-windows-setup.exe": "windows-x86_64",
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True, help="bare version, e.g. 0.1.2")
    ap.add_argument(
        "--tag", help="git tag the assets live under, e.g. v0.1.2 (with --repo)"
    )
    ap.add_argument("--repo", help="owner/name, e.g. coco15096800261/starsea")
    ap.add_argument(
        "--base-url",
        help="self-hosted download base, e.g. https://starsea.qingteng.xin/releases",
    )
    ap.add_argument(
        "--dist", required=True, type=pathlib.Path, help="staged artifacts dir"
    )
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument(
        "--notes", default="", help="release notes line shown in the update prompt"
    )
    args = ap.parse_args()

    if args.base_url:
        base = args.base_url.rstrip("/") + "/"
    elif args.repo and args.tag:
        base = f"https://github.com/{args.repo}/releases/download/{args.tag}/"
    else:
        print("error: pass --base-url, or both --repo and --tag", file=sys.stderr)
        return 1

    platforms: dict[str, dict[str, str]] = {}
    for asset, platform in ARTIFACTS.items():
        artifact = args.dist / asset
        sig = args.dist / (asset + ".sig")
        if not artifact.exists():
            print(
                f"warning: {asset} not in {args.dist} — skipping {platform}",
                file=sys.stderr,
            )
            continue
        if not sig.exists():
            print(
                f"warning: {asset} has no .sig — skipping {platform} (unsigned updates never install)",
                file=sys.stderr,
            )
            continue
        platforms[platform] = {
            "signature": sig.read_text().strip(),
            "url": f"{base}{asset}",
        }

    if not platforms:
        print(
            "error: no signed updater artifacts found — refusing to write an empty manifest",
            file=sys.stderr,
        )
        return 1

    manifest = {
        "version": args.version,
        "notes": args.notes,
        "pub_date": datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "platforms": platforms,
    }
    args.out.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {args.out} ({', '.join(sorted(platforms))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
