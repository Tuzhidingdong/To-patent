# To-patent

A modular, evidence-traceable toolkit for preparing Chinese patent application materials.

## Workflow

The CLI exposes four isolated modes: draft, revise, audit, and submit. Cross-module data contracts live in core/schema.py. See SKILL.md for operating rules and NOTICE.md for third-party attribution.

## Quick start

    python -m pip install -r requirements.txt
    python to_patent.py --mode draft
    pytest core/

The submission module tracks progress; it does not silently sign or file documents on behalf of an applicant.
