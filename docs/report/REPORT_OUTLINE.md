# Technical Report Outline

> Follow the exact page limit, required sections and submission instructions in the official brief. This outline is a drafting aid, not a substitute for the rubric.

1. **Introduction and requirements**
   - Teras Hub scenario and engineering goals.
   - Constraints, assumptions and scope.

2. **Architecture and design decisions**
   - Network topology and addressing.
   - Underlay, overlays and tenant/BMS boundaries.
   - Summary of relevant ADRs.

3. **Implementation**
   - C1 intent and YANG validation.
   - C2 underlay and tenant overlays.
   - C3 two implementations of the selected function.
   - C4 safe change pipeline.
   - C5 monitoring and recovery.
   - C6 security protection.

4. **Evaluation and evidence**
   - Test methodology and reproducibility.
   - C3 measured comparison.
   - Tenant isolation, drift/idempotency, monitoring/recovery and security test results.

5. **Curveball response** (complete after release)
   - Observed symptom and reproduction.
   - Root-cause analysis.
   - At least two alternatives considered.
   - Chosen fix and justification.
   - Automated fix through the pipeline.
   - Regression/prevention check and evidence.

6. **Limitations and conclusion**
   - What works, known limitations and future improvements.

7. **References**
   - Cite technical documentation and other sources used.
