from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import Counter
from pathlib import Path

from email_validator import EmailNotValidError, validate_email

from .config import load_config
from .crypto import (
    email_fingerprint,
    generate_keypair,
    load_public_key,
    verify_token,
)
from .db import init_db, reset_email


def cmd_init_keys(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    selected = (
        [settings.surveys[args.survey]]
        if args.survey
        else list(settings.surveys.values())
    )
    for survey in selected:
        created = generate_keypair(survey.private_key, survey.public_key)
        status = "created" if created else "already exists"
        print(f"{survey.survey_id}: {status}")
        print(f"  private: {survey.private_key}")
        print(f"  public:  {survey.public_key}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    survey = settings.surveys[args.survey]
    ok = verify_token(args.token, survey.survey_id, load_public_key(survey.public_key))
    print("VALID" if ok else "INVALID")
    return 0 if ok else 1


def cmd_filter_csv(args: argparse.Namespace) -> int:
    settings = load_config(args.config)
    survey = settings.surveys[args.survey]
    public_key = load_public_key(survey.public_key)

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

    fingerprint = email_fingerprint(settings.app.hmac_secret(), survey.survey_id, email)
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
        default=os.getenv("CONFIG_PATH", "config/surveys.yml"),
        help="YAML configuration path",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-keys", help="Generate missing Ed25519 keypairs")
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
