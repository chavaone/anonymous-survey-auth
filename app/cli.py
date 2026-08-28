from __future__ import annotations

import argparse
import csv
import os
import secrets
import sys
from collections import Counter
from pathlib import Path

import yaml
from email_validator import EmailNotValidError, validate_email

from .config import load_config
from .crypto import (
    email_fingerprint,
    generate_keypair_pem,
    load_public_key_pem,
    verify_token,
)
from .db import init_db, reset_email


class _ConfigDumper(yaml.SafeDumper):
    pass


def _str_presenter(dumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_ConfigDumper.add_representer(str, _str_presenter)


def _dump_config(path: Path, raw: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        yaml.dump(raw, Dumper=_ConfigDumper, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8",
    )
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def cmd_init_config(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    if config_path.exists():
        print(f"Configuration already exists: {config_path}")
        return 0

    example_path = Path(args.example)
    raw = yaml.safe_load(example_path.read_text(encoding="utf-8")) or {}
    security = raw.setdefault("security", {})
    security["hmac_secret"] = secrets.token_urlsafe(48)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    _dump_config(config_path, raw)
    print(f"Created: {config_path}")
    print("A random HMAC secret was generated. Edit SMTP settings and surveys, then run init-keys.")
    return 0


def cmd_init_keys(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    surveys = raw.get("surveys")
    if not isinstance(surveys, dict):
        raise RuntimeError("surveys must be a YAML mapping")

    selected_ids = [args.survey] if args.survey else list(surveys.keys())
    changed = False

    for survey_id in selected_ids:
        if survey_id not in surveys:
            raise KeyError(survey_id)
        item = surveys[survey_id]
        if not isinstance(item, dict):
            raise RuntimeError(f"surveys.{survey_id} must be a YAML mapping")

        signing = item.setdefault("signing", {})
        if not isinstance(signing, dict):
            raise RuntimeError(f"surveys.{survey_id}.signing must be a YAML mapping")

        private_pem = str(signing.get("private_key") or "").strip()
        public_pem = str(signing.get("public_key") or "").strip()
        if private_pem or public_pem:
            if private_pem and public_pem:
                print(f"{survey_id}: already exists")
                continue
            raise RuntimeError(
                f"{survey_id}: only one signing key is configured; refusing to overwrite"
            )

        private_pem, public_pem = generate_keypair_pem()
        signing["private_key"] = private_pem
        signing["public_key"] = public_pem
        changed = True
        print(f"{survey_id}: created")

    if changed:
        # Atomic replace. Multiline PEM values are written as readable YAML blocks.
        _dump_config(config_path, raw)
        print(f"Updated: {config_path}")

    # Ensure the resulting configuration is fully valid.
    load_config(config_path)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    survey = settings.surveys[args.survey]
    ok = verify_token(args.token, survey.survey_id, load_public_key_pem(survey.public_key_pem))
    print("VALID" if ok else "INVALID")
    return 0 if ok else 1


def cmd_filter_csv(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    survey = settings.surveys[args.survey]
    public_key = load_public_key_pem(survey.public_key_pem)

    input_path = Path(args.input)
    output_path = Path(args.output)

    with input_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or args.token_column not in reader.fieldnames:
            print(
                f"Token column {args.token_column!r} not found. Columns: {reader.fieldnames}",
                file=sys.stderr,
            )
            return 2
        rows = list(reader)
        fieldnames = list(reader.fieldnames)

    valid_signature: list[bool] = []
    normalized_tokens: list[str] = []
    for row in rows:
        token = (row.get(args.token_column) or "").strip()
        normalized_tokens.append(token)
        valid_signature.append(verify_token(token, survey.survey_id, public_key))

    counts = Counter(
        token for token, valid in zip(normalized_tokens, valid_signature) if valid
    )

    accepted: list[dict[str, str]] = []
    invalid_count = 0
    duplicate_rows = 0
    for row, token, valid in zip(rows, normalized_tokens, valid_signature):
        if not valid:
            invalid_count += 1
            continue
        if counts[token] != 1:
            duplicate_rows += 1
            continue
        clean = dict(row)
        if not args.keep_token:
            clean.pop(args.token_column, None)
        accepted.append(clean)

    output_fields = fieldnames if args.keep_token else [f for f in fieldnames if f != args.token_column]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(accepted)

    duplicate_token_count = sum(1 for count in counts.values() if count > 1)
    print(f"Rows read:          {len(rows)}")
    print(f"Accepted:           {len(accepted)}")
    print(f"Invalid signatures: {invalid_count}")
    print(f"Duplicate tokens:   {duplicate_token_count} ({duplicate_rows} rows rejected)")
    print(f"Output:             {output_path}")
    return 0


def cmd_reset_email(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    survey = settings.surveys[args.survey]
    try:
        email = validate_email(args.email, check_deliverability=False).normalized.casefold()
    except EmailNotValidError as exc:
        print(f"Invalid email: {exc}", file=sys.stderr)
        return 2
    domain = email.rsplit("@", 1)[1].rstrip(".")
    if domain not in survey.allowed_domains:
        print("Email domain is not allowed for this survey", file=sys.stderr)
        return 2

    fingerprint = email_fingerprint(settings.security.secret_bytes(), survey.survey_id, email)
    init_db(settings.app.database_path)
    removed = reset_email(settings.app.database_path, survey.survey_id, fingerprint)
    print("RESET" if removed else "NOT_FOUND")
    print(
        "Warning: only reset when delivery genuinely failed; if the previous email arrived, "
        "this address could obtain a second valid token."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Survey credential service utilities")
    parser.add_argument(
        "--config",
        default=os.getenv("CONFIG_PATH", "config/config.yml"),
        help="YAML configuration path",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-config", help="Create config.yml from the bundled example")
    p.add_argument("--example", default="/srv/config.example.yml", help="Example configuration path")
    p.set_defaults(func=cmd_init_config)

    p = sub.add_parser("init-keys", help="Generate missing Ed25519 keypairs inside config.yml")
    p.add_argument("--survey", help="Only initialize this survey")
    p.set_defaults(func=cmd_init_keys)

    p = sub.add_parser("verify", help="Verify one token with the public key")
    p.add_argument("--survey", required=True)
    p.add_argument("token")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("filter-csv", help="Validate a Google Forms CSV and remove bad/duplicate tokens")
    p.add_argument("--survey", required=True)
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--token-column", required=True, help="Exact CSV header containing the token")
    p.add_argument("--keep-token", action="store_true", help="Keep token column in output (not recommended)")
    p.set_defaults(func=cmd_filter_csv)

    p = sub.add_parser("reset-email", help="Allow one address to request again after a confirmed delivery failure")
    p.add_argument("--survey", required=True)
    p.add_argument("email")
    p.set_defaults(func=cmd_reset_email)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except KeyError as exc:
        print(f"Unknown survey: {exc.args[0]}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
