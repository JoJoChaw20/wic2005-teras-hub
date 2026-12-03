# Team Responsibilities

## Official work allocation

| Student ID | Member | Components | Main role |
|---|---|---|---|
| 4919 | Sim Jing Jia | C2 | Network foundation and tenant overlays |
| 4903 | Cheong Li Hua | C3 | Traditional/programmatic comparison |
| 4982 | Yap Zhe Cheng | C1 + C4 | Intent schema and automation |
| 5019 | Chaw Yen Hua | C5 + C6 | Monitoring, recovery and security |

## 4919 — Sim Jing Jia — C2: Underlay and tenants

**Owns**
- Topology design and implementation.
- Underlay connectivity and routing.
- Primary/backup paths as required.
- VXLAN tenant overlays.
- Tenant isolation and BMS reachability policy integration.

**Expected outputs**
- Topology source/configuration.
- Address/VLAN/VNI mapping.
- Build/run instructions for the network.
- Connectivity, isolation and link-failure test results.
- Diagram and evidence saved under `evidence/c2/`.

**Dependencies**
- Agree addressing and device names with the whole team.
- Provide stable topology/interface details to C3, C4 and C5/C6.
- Coordinate policy enforcement points with C6.

**Ready for integration when**
- The network can be built from documented commands.
- Required hosts and paths are reachable.
- Tenant isolation and BMS restrictions pass tests.
- Backup-path behaviour is demonstrated.

## 4903 — Cheong Li Hua — C3: One job, two ways

**Owns**
- Select one allowed network function with group agreement.
- Implement the function using a traditional method.
- Implement the same function using OpenFlow or P4 as appropriate.
- Design and run comparable experiments.
- Analyse measurements and trade-offs.

**Expected outputs**
- Separate traditional and programmable implementation.
- Repeatable test procedure.
- Raw results and comparison table/graph.
- Recommendation supported by evidence.
- Evidence saved under `evidence/c3/`.

**Dependencies**
- Coordinate topology and failure/test conditions with C2.
- Coordinate programmable device/API assumptions with C4.
- Do not change shared addressing or topology without agreement.

**Ready for integration when**
- Both implementations perform the same intended function.
- Tests are repeatable and conditions are documented.
- Measurements are actual observations, not estimates.

## 4982 — Yap Zhe Cheng — C1 + C4: Intent and safe change pipeline

**Owns**
- Structured network intent.
- YANG model and validation examples.
- Validation, plan, apply and verify pipeline.
- API integration for applying changes.
- Idempotency and drift detection.

**Expected outputs**
- Intent file(s), YANG model and valid/invalid samples.
- Validation command and results.
- Pipeline source and configuration.
- Demonstrations of dry-run/plan, apply, rerun and drift detection.
- Evidence saved under `evidence/c1/` and `evidence/c4/`.

**Dependencies**
- Agree the intent schema with C2 before implementation.
- Agree API endpoints and payloads with the network implementation.
- Expose a clear interface for C5 recovery actions if remediation uses the pipeline.

**Ready for integration when**
- Invalid intent is rejected before applying.
- Plan output is understandable.
- Apply uses the agreed API/interface.
- Re-running is safe and drift is detected.

## 5019 — Chaw Yen Hua — C5 + C6: Monitoring and security

**Owns**
- Selection and collection of at least two network metrics.
- Dashboard or clear visualisation.
- Automatic recovery/remediation with safeguards.
- Security risk assessment.
- At least one implemented and tested security protection.

**Expected outputs**
- Metric collection code/configuration and dashboard.
- Recovery logic, trigger thresholds and safety controls.
- Normal/fault/recovery evidence.
- Risk assessment and implemented security control.
- Positive and negative security tests.
- Evidence saved under `evidence/c5/` and `evidence/c6/`.

**Dependencies**
- Obtain interface/link/host details from C2.
- Coordinate remediation mechanism with C4.
- Coordinate tenant/BMS security boundary with C2.

**Ready for integration when**
- Two or more metrics are collected and displayed.
- A fault triggers the intended recovery action.
- Safeguards prevent uncontrolled repeated actions.
- Security control blocks the prohibited action and allows the intended action.

## Shared responsibilities

All members must:
- Attend design and integration discussions.
- Review the overall architecture and understand how components connect.
- Write or contribute to the ADR for their component(s).
- Commit their own work and explain their changes.
- Provide evidence and help with end-to-end testing.
- Draft their report section and prepare their presentation contribution.
- Complete their own individual reflection and peer rating.

## Cross-component integration owners

| Integration interface | Lead coordination |
|---|---|
| C1 intent ↔ C2 topology/tenant configuration | 4982 + 4919 |
| C2 topology ↔ C3 comparison experiments | 4919 + 4903 |
| C1/C4 pipeline ↔ C2 network API | 4982 + 4919 |
| C2 network telemetry ↔ C5 monitoring | 4919 + 5019 |
| C4 pipeline ↔ C5 automated recovery | 4982 + 5019 |
| C2 tenant boundaries ↔ C6 security policy | 4919 + 5019 |
| C3 programmable method ↔ C4 deployment workflow | 4903 + 4982 |
