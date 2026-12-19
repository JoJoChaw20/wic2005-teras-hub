# Teras Hub project and submission plan

The integrated implementation is accepted at `2ac09f21f264ffdda81134bc50c85091564a9ce6` on `feature/c5-c6-integration`. Phase 5 passed scoped C1–C6 integration. Remote `main` was `fefa765332776575df027e4abccd550153c9d708` at the Phase 6 check. [Final integration matrix](../evidence/integration/phase5-run-01/acceptance.md)

| Component | Assigned owner | Accepted implementation |
|---|---|---|
| C1 | Yap Zhe Cheng (4982) | Approved intent, strict YANG and semantic validation, and canonical fingerprints |
| C2 | Sim Jing Jia (4919) | Dual-spine OSPF fabric, VLAN/VXLAN overlays and one verified integrated spine outage and restoration |
| C3 | Cheong Li Hua (4903) | Paired OpenFlow/nftables comparison with OpenFlow selected for integration |
| C4 | Yap Zhe Cheng (4982) | Protected read, plan, apply, verification, drift and operation history |
| C5 | Chaw Yen Hua (5019) | Genuine monitoring, local notifications, observation-only decisions and guarded rule-10 repair |
| C6 | Chaw Yen Hua (5019) | Separate roles, loopback-only management, a validation-only service, scope checks and audit |

[Technical report material](report/FINAL_TECHNICAL_MATERIAL.md) · [Evidence index](EVIDENCE_INDEX.md) · [Demo](FINAL_DEMO.md) · [Presentation notes](PRESENTATION_NOTES.md)

## Submission items for the group to confirm

The official assignment brief and marking rubric were unavailable in the tracked repository and supplied attachments reviewed for Phase 6. Confirm the official deadline, submission channel and files, naming rules, report template and page limit, presentation or recording format and duration, participation requirements, and any curveball, individual reflection, peer rating or AI declaration requirements. The checklist below is a planning aid.

- Review and assemble the group report using the report-ready Markdown. Review final figures, authorship and citations, then export the required submission format.
- Agree on the presentation format, speaker allocation, evidence selections and backup plan. Existing accepted manual evidence supports the live demo fallback.
- Confirm repository visibility and any lecturer access requirements. The team owns the merge, final review and submission.
- Each team member supplies any required individual reflection, peer ratings and declaration. Confirm any lecturer-issued curveball separately.

## AI assistance record for owner review

OpenAI Codex assisted with drafting and editing these Phase 6 documents, cross-checking wording against source and recorded evidence, and checking repository links and staging hygiene. Earlier C5/C6 work in this workspace also used Codex for implementation, test and evidence support. This records actual assistance for the team to review before submission. Use the lecturer's prescribed declaration format and classification if required.

The existing C2 disclosure is preserved below as attributed. Phase 6 adds no new claim about the other members' AI use, reflections, ratings or approvals.

**C2 — Sim Jing Jia (4919) · Level 3 (Open)**

I used ChatGPT mainly to check and debug the C2 lab. It helped me brainstorm ways to restore both ECMP paths after a link failure and explained why OSPF neighbours could return to the FULL state while Linux still showed only one next hop. I also used it for help editing the network configuration and fixing packet capture errors in the test scripts.

I reran the live test suite on my laptop and reported a mismatch in the packet counts. The coding agent corrected the offline checker and verified my run using the unchanged captures. The [C2 evidence record](../evidence/c2/README.md) documents the original runs and their limitations.
