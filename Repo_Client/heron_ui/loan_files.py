"""Simple Loan Files screen and real Dashboard figures. `g` is the app's globals()."""

from collections import Counter
from datetime import date
import json

import streamlit as st


def stage(status):
    s = str(status).lower()
    for words, name in (
        (("return", "reject", "sent back"), "Sent back"),
        (("pending", "submit", "review"), "With checker"),
        (("approved", "complete", "closed"), "Completed"),
        (("draft",), "Being prepared"),
    ):
        if any(w in s for w in words):
            return name
    return "Other"


def _cases(g, conn):
    rows = conn.execute(
        "SELECT case_id,case_name,loan_reference,status,documents_json,"
        "critical_count,major_count,assigned_to,due_date,created_at,updated_at "
        "FROM audit_cases ORDER BY updated_at DESC"
    ).fetchall()
    return [r for r in rows if g["can_view_case"](conn, r[0])]


def _documents(raw):
    try:
        return len(json.loads(raw or "[]"))
    except (TypeError, ValueError):
        return 0


def figures(g):
    """Build dashboard aggregates from the existing SQLite workflow store.

    Every child-table query is constrained to cases already authorized by
    _cases()/can_view_case(). Missing optional tables produce empty charts.
    """
    conn = g["_workflow_db"]()
    try:
        rows = _cases(g, conn)
        today = date.today()

        # A real reporting-period filter over the authenticated user's visible cases.
        def parse_date_for_filter(value):
            try:
                return date.fromisoformat(str(value or "")[:10])
            except (TypeError, ValueError):
                return None

        visible_created_dates = [
            parse_date_for_filter(r[9])
            for r in rows
            if parse_date_for_filter(r[9]) is not None
        ]
        default_start = (
            min(visible_created_dates)
            if visible_created_dates
            else today.replace(day=1)
        )
        selected_period = st.date_input(
            "Reporting period",
            value=(default_start, today),
            key="heron_dashboard_reporting_period",
        )
        if isinstance(selected_period, tuple) and len(selected_period) == 2:
            period_start, period_end = selected_period
            rows = [
                r
                for r in rows
                if (
                    not parse_date_for_filter(r[9])
                    or period_start <= parse_date_for_filter(r[9]) <= period_end
                )
            ]

        def has_table(name):
            return (
                conn.execute(
                    """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = %s
                """,
                    (name,),
                ).fetchone()
                is not None
            )

        def child_rows(table, columns):
            if not rows or not has_table(table):
                return []
            case_ids = [r[0] for r in rows]
            placeholders = ",".join("?" for _ in case_ids)
            # table/columns are internal constants, never user input.
            return conn.execute(
                f"SELECT {columns} FROM {table} WHERE case_id IN ({placeholders})",
                case_ids,
            ).fetchall()

        def parse_day(value):
            try:
                return date.fromisoformat(str(value or "")[:10])
            except (TypeError, ValueError):
                return None

        def month(value):
            day = parse_day(value)
            return day.strftime("%Y-%m") if day else None

        def sorted_pairs(counter):
            items = counter.items() if hasattr(counter, "items") else counter
            return sorted(items, key=lambda item: str(item[0]))

        case_status = Counter()
        intake_month = Counter()
        completed_month = Counter()
        case_age = Counter()
        due_status = Counter()
        assignees = Counter()
        stage_counts = Counter()
        turnaround = []
        turnaround_month = Counter()
        doc_types = Counter()
        docs_per_case = Counter()
        ocr_month = Counter()
        overdue_cases = 0
        completed_cases = 0
        total_docs = 0

        case_lookup = {}
        for r in rows:
            (
                case_id,
                name,
                loan_ref,
                status,
                docs_json,
                critical,
                major,
                assigned,
                due,
                created,
                updated,
            ) = r
            status_name = stage(status or "Draft")
            case_status[status_name] += 1
            stage_counts[status_name] += 1
            created_day = parse_day(created)
            updated_day = parse_day(updated)
            due_day = parse_day(due)
            if created_day:
                intake_month[created_day.strftime("%Y-%m")] += 1
                age = max(0, (today - created_day).days)
                if status_name != "Completed":
                    bucket = (
                        "0–7 days"
                        if age <= 7
                        else "8–15 days"
                        if age <= 15
                        else "16–30 days"
                        if age <= 30
                        else "Over 30 days"
                    )
                    case_age[bucket] += 1
            if status_name == "Completed":
                completed_cases += 1
                if updated_day:
                    completed_month[updated_day.strftime("%Y-%m")] += 1
                if created_day and updated_day and updated_day >= created_day:
                    days = (updated_day - created_day).days
                    turnaround.append(days)
                    if updated_day:
                        turnaround_month[updated_day.strftime("%Y-%m")] += days
            else:
                if due_day:
                    if due_day < today:
                        overdue_cases += 1
                        due_status["Overdue"] += 1
                    elif (due_day - today).days <= 7:
                        due_status["Due within 7 days"] += 1
                    else:
                        due_status["Due later"] += 1
                else:
                    due_status["No due date"] += 1
            assignees[str(assigned or "Unassigned")] += 1
            try:
                docs = json.loads(docs_json or "[]")
                docs = docs if isinstance(docs, list) else []
            except (TypeError, ValueError):
                docs = []
            docs_per_case[str(name or loan_ref or case_id)] += len(docs)
            total_docs += len(docs)
            for item in docs:
                if isinstance(item, dict):
                    label = (
                        item.get("document_type")
                        or item.get("type")
                        or item.get("category")
                        or item.get("name")
                        or "Unclassified"
                    )
                else:
                    label = str(item or "Unclassified")
                doc_types[str(label)[:60]] += 1
            case_lookup[case_id] = {
                "created": created,
                "updated": updated,
                "status": status_name,
            }
        # Exception records
        exceptions = child_rows(
            "audit_exceptions",
            "severity,priority,status,category,title,assigned_to,due_date,created_at,resolved_at",
        )
        ex_severity, ex_category, ex_status = Counter(), Counter(), Counter()
        ex_ageing, ex_assignee, ex_titles = Counter(), Counter(), Counter()
        ex_overdue = 0
        for (
            sev,
            priority,
            status,
            category,
            title,
            assigned,
            due,
            created,
            resolved,
        ) in exceptions:
            ex_severity[str(sev or "Unspecified")] += 1
            ex_category[str(category or "Uncategorised")] += 1
            ex_status[str(status or "Unknown")] += 1
            ex_assignee[str(assigned or "Unassigned")] += 1
            ex_titles[str(title or "Untitled")[:65]] += 1
            if str(status or "").casefold() not in {"resolved", "closed", "waived"}:
                age_day = parse_day(created)
                if age_day:
                    age = max(0, (today - age_day).days)
                    ex_ageing[
                        "0–7 days"
                        if age <= 7
                        else "8–15 days"
                        if age <= 15
                        else "16–30 days"
                        if age <= 30
                        else "Over 30 days"
                    ] += 1
                due_day = parse_day(due)
                if due_day and due_day < today:
                    ex_overdue += 1

        # Manually recorded findings
        manual = child_rows(
            "manual_findings", "severity,risk_category,status,title,created_at"
        )
        manual_severity, manual_category, manual_status = (
            Counter(),
            Counter(),
            Counter(),
        )
        for sev, category, status, title, created in manual:
            manual_severity[str(sev or "Unspecified")] += 1
            manual_category[str(category or "Uncategorised")] += 1
            manual_status[str(status or "Unknown")] += 1

        # Field review outcomes
        reviews = child_rows("field_reviews", "decision,severity,updated_at")
        review_decisions, review_severity = Counter(), Counter()
        for decision, severity, updated in reviews:
            review_decisions[str(decision or "Not reviewed")] += 1
            review_severity[str(severity or "Unspecified")] += 1

        # Document version history
        versions = child_rows("case_document_versions", "document_name,uploaded_at")
        upload_month, version_types = Counter(), Counter()
        for name, uploaded in versions:
            if month(uploaded):
                upload_month[month(uploaded)] += 1
            suffix = str(name or "").rsplit(".", 1)[-1].lower() if name else "unknown"
            version_types[suffix] += 1

        # Audit activity
        # Audit activity (PostgreSQL audit_events schema)
        case_ids = [str(r[0]) for r in rows]
        events = conn.execute(
            """
            SELECT actor_id, action, created_at
            FROM audit_events
            WHERE resource_type = 'loan_case'
              AND resource_id = ANY(%s)
            ORDER BY created_at DESC
            """,
            (case_ids,),
        ).fetchall()
        actions, actors, activity_month = Counter(), Counter(), Counter()
        for actor, action, event_time in events:
            actions[str(action or "Unspecified")] += 1
            actors[str(actor or "Unidentified")] += 1
            if month(event_time):
                activity_month[month(event_time)] += 1

        followups = child_rows("report_followup_items", "status,assigned_to,due_date")
        followup_status, followup_assignee = Counter(), Counter()
        for status, assigned, due in followups:
            followup_status[str(status or "Unknown")] += 1
            followup_assignee[str(assigned or "Unassigned")] += 1

        reconciliations = child_rows("report_reconciliation", "case_id")
        reconciliation_count = len(reconciliations)

        # Existing case-level severity and OCR counters.
        critical_total = sum(int(r[5] or 0) for r in rows)
        major_total = sum(int(r[6] or 0) for r in rows)
        ocr_failures = 0
        try:
            # OCR failure count is an existing case column; it is queried by case id.
            if rows:
                ids = [r[0] for r in rows]
                placeholders = ",".join("?" for _ in ids)
                ocr_failures = sum(
                    int(x[0] or 0)
                    for x in conn.execute(
                        f"SELECT ocr_failure_count FROM audit_cases WHERE case_id IN ({placeholders})",
                        ids,
                    ).fetchall()
                )
        except Exception:
            ocr_failures = 0

        total = len(rows)
        open_exceptions = sum(
            count
            for status, count in ex_status.items()
            if status.casefold() not in {"resolved", "closed", "waived"}
        )
        avg_turnaround = (
            round(sum(turnaround) / len(turnaround), 1) if turnaround else None
        )

        charts = {
            "case_status": sorted_pairs(case_status),
            "monthly_intake": sorted_pairs(intake_month)[-12:],
            "monthly_completed": sorted_pairs(completed_month)[-12:],
            "case_ageing": [
                (k, case_age.get(k, 0))
                for k in ("0–7 days", "8–15 days", "16–30 days", "Over 30 days")
            ],
            "due_sla": sorted_pairs(due_status),
            "exception_severity": sorted_pairs(ex_severity),
            "exception_category": sorted_pairs(ex_category.most_common(10)),
            "exception_status": sorted_pairs(ex_status),
            "exception_ageing": [
                (k, ex_ageing.get(k, 0))
                for k in ("0–7 days", "8–15 days", "16–30 days", "Over 30 days")
            ],
            "exception_assignee": sorted_pairs(ex_assignee.most_common(10)),
            "exception_titles": sorted_pairs(ex_titles.most_common(10)),
            "manual_severity": sorted_pairs(manual_severity),
            "manual_category": sorted_pairs(manual_category.most_common(10)),
            "manual_status": sorted_pairs(manual_status),
            "field_decisions": sorted_pairs(review_decisions),
            "field_severity": sorted_pairs(review_severity),
            "document_types": sorted_pairs(doc_types.most_common(10)),
            "documents_per_case": sorted_pairs(docs_per_case.most_common(10)),
            "document_versions": sorted_pairs(version_types),
            "document_upload_trend": sorted_pairs(upload_month)[-12:],
            "assignment_load": sorted_pairs(assignees.most_common(10)),
            "workflow_stages": sorted_pairs(stage_counts),
            "turnaround_days": [("Completed cases", v) for v in turnaround],
            "turnaround_month": [
                (k, round(v / max(1, completed_month.get(k, 1)), 1))
                for k, v in sorted_pairs(turnaround_month)[-12:]
            ],
            "audit_actions": sorted_pairs(actions.most_common(10)),
            "reviewer_activity": sorted_pairs(actors.most_common(10)),
            "audit_activity_trend": sorted_pairs(activity_month)[-12:],
            "followup_status": sorted_pairs(followup_status),
            "followup_assignee": sorted_pairs(followup_assignee.most_common(10)),
            "reconciliation_coverage": [
                ("Cases with reconciliation", reconciliation_count),
                ("Cases without reconciliation", max(0, total - reconciliation_count)),
            ]
            if total
            else [],
            "case_severity_totals": [
                ("Critical", critical_total),
                ("Major", major_total),
            ],
            "ocr_failures": [
                ("OCR failures", ocr_failures),
                ("No recorded OCR failures", max(0, total - ocr_failures)),
            ]
            if total
            else [],
            "exception_overdue": [
                ("Overdue exceptions", ex_overdue),
                ("Other open exceptions", max(0, open_exceptions - ex_overdue)),
            ],
        }

        return {
            "numbers": [
                ("Total files", total),
                ("Completed", completed_cases),
                ("In progress", max(0, total - completed_cases)),
                ("Overdue files", overdue_cases),
                ("Open exceptions", open_exceptions),
                ("Critical + major flags", critical_total + major_total),
                ("Documents", total_docs),
                (
                    "Avg. turnaround (days)",
                    avg_turnaround if avg_turnaround is not None else "—",
                ),
            ],
            "charts": charts,
            "scope_note": "All case and related-record aggregates are restricted to cases visible to your authenticated account.",
            "data_available": bool(rows),
        }
    finally:
        conn.close()


def _save_current(g):
    if st.session_state.get("scan_pdfs"):
        conn = g["_workflow_db"]()
        case_id = g["_workflow_case_id"]()
        g["_ensure_workflow_case"](
            conn,
            case_id,
            st.session_state.get("_heron_last_processed_name", "Loan document set"),
            g["_authenticated_identity"]()[0],
        )
        g["_persist_case_snapshot"](conn, case_id)
        conn.commit()
        conn.close()


def _open_file(g):
    if st.button("Back to file list", icon=":material/arrow_back:"):
        _save_current(g)
        g["_clear_case_state"]()
        st.rerun()
    header = st.container()
    names = ["Documents", "Check details", "Repayment", "Issues", "Approval", "Report"]
    tabs = dict(zip(names, st.tabs(names)))
    with tabs["Documents"]:
        g["render_task_workspace"]()
    g["enforce_case_rules"]()
    with tabs["Check details"]:
        g["render_interactive_pdf_viewer"]()
        g["render_field_review_and_workflow"](
            {"findings": tabs["Issues"], "approval": tabs["Approval"]}
        )
    with tabs["Repayment"]:
        g["render_reconciliation_tab"]()
    with tabs["Issues"]:
        g["render_manual_findings"]()
        g["render_report_followup_register"]()
    with tabs["Report"]:
        g["render_audit_downloads"]()
    _save_current(g)
    with header:
        g["render_case_header"]()


def render(g):
    if not g["DEV_MODE"]:
        g["render_signout_button"]()
    if st.session_state.get("scan_pdfs") or st.session_state.get(
        "_heron_resumed_case_id"
    ):
        _open_file(g)
        return
    if st.toggle("Upload documents"):
        g["render_task_workspace"]()
        g["enforce_case_rules"]()
        if st.session_state.get("scan_pdfs"):
            _save_current(g)
            st.rerun()
    conn = g["_workflow_db"]()
    rows = _cases(g, conn)
    search = st.text_input("Search", placeholder="File name or status").strip().lower()
    table = {
        r[0]: {
            "File": r[2] or r[1] or r[0],
            "Status": r[3] or "Draft",
            "Documents": _documents(r[4]),
            "Open issues": g["dashboard_extras"](conn, r[0]).get("Open exceptions", 0),
        }
        for r in rows
    }
    table = {
        k: v for k, v in table.items() if search in f"{v['File']} {v['Status']}".lower()
    }
    if not table:
        st.info("No loan files found.")
    else:
        st.dataframe(list(table.values()), use_container_width=True, hide_index=True)
        chosen = st.selectbox(
            "File", list(table), format_func=lambda k: table[k]["File"]
        )
        if st.button("Open file", type="primary"):
            if g["_restore_case"](conn, chosen):
                st.rerun()
            st.error("This file could not be opened.")
        actor, can_make = g["_authenticated_identity"]()[:2]
        if can_make:
            with st.expander("Assign this file"):
                person = st.text_input("Auditor", key="simple_person")
                due = st.date_input("Due date", key="simple_due")
                if st.button("Save", disabled=not g["_case_editable"](conn, chosen)):
                    conn.execute(
                        "UPDATE audit_cases SET assigned_to=?,due_date=?,updated_at=? WHERE case_id=?",
                        (person.strip(), due.isoformat(), g["_utc_now"](), chosen),
                    )
                    g["_workflow_event"](
                        conn,
                        chosen,
                        actor,
                        "Case assignment updated",
                        f"assigned_to={person}; due_date={due}",
                    )
                    conn.commit()
                    st.success("Saved.")
    conn.close()
