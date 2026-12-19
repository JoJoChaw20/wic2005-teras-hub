# Evidence index

Use the [Phase 5 acceptance matrix](../evidence/integration/phase5-run-01/acceptance.md) as the final integration reference.

| Claim | Evidence type | Repository evidence |
|---|---|---|
| Approved intent and canonical fingerprints, invalid fixtures | Final offline and live | [Offline regression](../evidence/integration/phase5-run-01/offline-core.txt) · [Live admission and fingerprint checks](../evidence/integration/phase5-run-01/live-checks.jsonl) |
| Topology, FULL adjacency, ECMP availability, spine outage/restoration | Phase 5 live | [Fabric and VLAN/VNI readback](../evidence/integration/phase5-run-01/fabric.json) |
| Comprehensive tenant and BMS isolation cases | Archived C2/C3, revalidated offline | [C2 archive revalidation](../evidence/integration/phase5-run-01/archived-c2.txt) · [C3 archive revalidation](../evidence/integration/phase5-run-01/archived-c3.txt) |
| Representative dual-stack identity, allowed service, expected denial and BMS boundaries | Phase 5 live | [Native probe and tenant checks](../evidence/integration/phase5-run-01/live-checks.jsonl) |
| Traditional versus programmable results | Archived paired Ubuntu trials | [Method and interpretation](../evidence/c3/run-04/README.md) · [Measured comparison](../evidence/c3/run-04/c3/comparison.md) |
| No-op, stale and used plan refusal, protected roles and zero additional writes | Phase 5 live and offline | [Live check records](../evidence/integration/phase5-run-01/live-checks.jsonl) · [Redacted audit](../evidence/integration/phase5-run-01/audit.jsonl) |
| Authenticated dashboard, Prometheus scrape and local notification | Phase 5 live provisioning and synthetic notification against the local receiver | [Grafana and notification log](../evidence/integration/phase5-run-01/grafana.txt) |
| Observation-only decisions | Phase 3 live and Phase 5 compatibility | [Phase 3 acceptance](../evidence/c5-c6/phase3-run-01/acceptance.md) · [Phase 5 live checks](../evidence/integration/phase5-run-01/live-checks.jsonl) |
| Guarded measured recovery, controls and writes | Phase 4 automated live and manual live, rechecked in Phase 5 | [Automated timeline](../evidence/c5-c6/phase4-run-01/timing.json) · [Manual decisions](../evidence/c5-c6/phase4-manual-run-01/manual-scheduler.jsonl) · [Manual operation](../evidence/c5-c6/phase4-manual-run-01/operations.json) |
| C6 management confinement and runtime isolation | Phase 5 live and offline | [Lab isolation](../evidence/integration/phase5-run-01/isolation.txt) · [Monitoring isolation](../evidence/integration/phase5-run-01/monitoring-isolation.txt) · [Credential audit summary](../evidence/integration/phase5-run-01/verification.txt) |
| SSH deployment | Documentation | [Local forwarding procedure](../security/README.md#remote-access-through-ssh) |
| Historical evidence and cleanup | Phase 5 | [Historical hashes](../evidence/integration/phase5-run-01/historical.txt) · [Docker cleanup](../evidence/integration/phase5-run-01/cleanup.txt) |

For the report or presentation, use the [manual Phase 4 restored Grafana screenshot](../evidence/c5-c6/phase4-manual-run-01/grafana-restored.png) for dual-stack service and expected denial. Pair it with the [verified operation record](../evidence/c5-c6/phase4-manual-run-01/operations.json) to establish actual recovery. The banner is static dashboard copy. Use the [Phase 1C unavailable screenshot](../evidence/c5/phase1c-dashboard-polish/unavailable-1920x1080.png) only to illustrate display behavior, and the [manual final state](../evidence/c5-c6/phase4-manual-run-01/final-state.json) to establish admission was disabled.
