"""Parse and validate reviewer nomination CSV files."""

from collections import Counter, defaultdict
from reviews.groups import groups_for

from django.core.exceptions import ValidationError
from django.core.validators import validate_email


HEADERS = {
    "participant_name": "participantname",
    "participant_email": "participantemail",
    "rater_name": "ratername",
    "rater_email": "rateremail",
    "rater_group": "ratergroup",
    "source": "source",
}



def _normal(value):
    return "".join(character for character in value.lower() if character.isalnum())


def parse_nomination_csv(raw, read_table, organization=None):
    """Return a read-only preview of a reviewer nomination CSV."""
    groups = groups_for(organization)
    codes = {group.code: group for group in groups}
    aliases = {}

    for group in groups:
        names = {
            group.code,
            str(group.text("short")),
            str(group.label),
            group.name,
            *group.names.values(),
        }
        for value in names:
            if value:
                aliases.setdefault(_normal(str(value)), set()).add(group.code)

    # Accept singular 'Other' for a configured group of kind 'other'.
    # Multiple matching groups remain ambiguous and are rejected.
    other_codes = {
        group.code for group in groups
        if group.kind == "other"
    }
    if other_codes:
        aliases.setdefault(_normal("Other"), set()).update(other_codes)

    # Preserve historical CSV names for the built-in groups.
    historical = {
        "supervisor": "manager",
        "line manager": "manager",
        "direct reports": "direct_report",
        "directreport": "direct_report",
    }
    for label, code in historical.items():
        if code in codes:
            aliases.setdefault(_normal(label), set()).add(code)

    headers, rows = read_table(raw)
    normalized_headers = [_normal(header) for header in headers]
    indexes = {}

    for field, expected in HEADERS.items():
        indexes[field] = next(
            (
                index
                for index, header in enumerate(normalized_headers)
                if header == expected
            ),
            None,
        )

    required = (
        "participant_name",
        "participant_email",
        "rater_name",
        "rater_email",
        "rater_group",
    )
    missing = [
        field.replace("_", " ").title()
        for field in required
        if indexes[field] is None
    ]

    preview = {
        "errors": [],
        "warnings": [],
        "participants": [],
        "stats": {
            "rows": 0,
            "participants": 0,
            "assignments": 0,
            "existing_raters": 0,
            "new_raters": 0,
            "duplicates": 0,
            **{group.code: 0 for group in groups},
        },
        "groups": [
            {"code": group.code, "label": str(group.text("short"))}
            for group in groups
        ],
        "rater_emails": set(),
    }

    if missing:
        preview["errors"].append(
            "Missing required columns: " + ", ".join(missing)
        )
        return preview

    def cell(row, field):
        index = indexes[field]
        return row[index].strip() if index is not None and index < len(row) else ""

    assignments = []
    seen = set()
    groups_by_pair = defaultdict(set)
    participant_names = {}
    participant_order = []

    for line_number, row in enumerate(rows, start=2):
        participant_name = cell(row, "participant_name")
        participant_email = cell(row, "participant_email").lower()
        rater_name = cell(row, "rater_name")
        rater_email = cell(row, "rater_email").lower()
        raw_group = cell(row, "rater_group")
        source = cell(row, "source")

        # Exported blank Peer rows are templates, not assignments.
        if not rater_name and not rater_email:
            continue

        preview["stats"]["rows"] += 1
        line_errors = []

        if not participant_name:
            line_errors.append("participant name is empty")
        try:
            validate_email(participant_email)
        except ValidationError:
            line_errors.append(
                f'participant email "{participant_email}" is invalid'
            )

        if not rater_name:
            line_errors.append("rater name is empty")
        try:
            validate_email(rater_email)
        except ValidationError:
            line_errors.append(f'rater email "{rater_email}" is invalid')

        matches = aliases.get(_normal(raw_group), set())
        category = next(iter(matches)) if len(matches) == 1 else None

        if category is None:
            line_errors.append(
                f'rater group "{raw_group}" is not an active, '
                'unambiguous reviewer group'
            )

        if line_errors:
            preview["errors"].append(
                f"Line {line_number}: " + "; ".join(line_errors) + "."
            )
            continue

        if participant_email not in participant_names:
            participant_names[participant_email] = participant_name
            participant_order.append(participant_email)
        elif participant_names[participant_email] != participant_name:
            preview["warnings"].append(
                f'Participant {participant_email} has more than one name: '
                f'"{participant_names[participant_email]}" and '
                f'"{participant_name}".'
            )

        key = (participant_email, rater_email, category)
        if key in seen:
            preview["stats"]["duplicates"] += 1
            preview["warnings"].append(
                f"Line {line_number}: duplicate assignment for "
                f"{rater_email} as {raw_group} for {participant_email}."
            )
            continue
        seen.add(key)

        pair = (participant_email, rater_email)
        groups_by_pair[pair].add(category)

        assignments.append({
            "line": line_number,
            "participant_name": participant_name,
            "participant_email": participant_email,
            "rater_name": rater_name,
            "rater_email": rater_email,
            "category": category,
            "group": str(codes[category].text("short")),
            "source": source,
        })
        preview["stats"][category] += 1
        preview["rater_emails"].add(rater_email)

    for (participant_email, rater_email), categories in groups_by_pair.items():
        if len(categories) > 1:
            labels = ", ".join(sorted(categories))
            preview["warnings"].append(
                f"{rater_email} appears in multiple groups for "
                f"{participant_email}: {labels}."
            )

    by_participant = defaultdict(list)
    for assignment in assignments:
        by_participant[assignment["participant_email"]].append(assignment)

    for participant_email in participant_order:
        participant_assignments = by_participant[participant_email]
        categories = Counter(
            assignment["category"] for assignment in participant_assignments
        )
        preview["participants"].append({
            "name": participant_names[participant_email],
            "email": participant_email,
            "assignments": participant_assignments,
            "counts": {
                group.code: categories[group.code] for group in groups
            },
            "group_counts": [
                {"label": str(group.text("short")),
                 "count": categories[group.code]}
                for group in groups
            ],
        })

        if categories["self"] == 0:
            preview["warnings"].append(
                f"{participant_email} has no Self assignment."
            )
        elif categories["self"] > 1:
            preview["warnings"].append(
                f"{participant_email} has more than one Self assignment."
            )

    preview["stats"]["participants"] = len(preview["participants"])
    preview["stats"]["assignments"] = len(assignments)
    return preview


def proposed_chart_relationships(preview, organization):
    """Extract proposed reporting relationships from nomination assignments.

    Read-only. Does not modify people, memberships or review cycles.
    """
    from reviews.groups import MANAGER, DIRECT_REPORT, groups_for

    proposals = {}
    groups = {
        group.code: group.kind
        for group in groups_for(organization)
    }

    for participant in preview["participants"]:
        participant_email = participant["email"]

        for assignment in participant["assignments"]:
            kind = groups.get(assignment["category"])

            if kind == MANAGER:
                manager_email = assignment["rater_email"]
                employee_email = participant_email
                manager_name = assignment["rater_name"]
                employee_name = participant["name"]

            elif kind == DIRECT_REPORT:
                manager_email = participant_email
                employee_email = assignment["rater_email"]
                manager_name = participant["name"]
                employee_name = assignment["rater_name"]

            else:
                continue

            if manager_email == employee_email:
                continue

            key = (manager_email, employee_email)

            proposals[key] = {
                "manager_email": manager_email,
                "manager_name": manager_name,
                "employee_email": employee_email,
                "employee_name": employee_name,
            }

    return list(proposals.values())
