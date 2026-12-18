# USCIS Dashboard and EntailLab

The [USCIS Dashboard](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/) presents all 507 USCIS-AAO cases in DeonticBench v2. Browse cases, inspect the authorities, execute a published Prolog program or follow the evidence links in a human-reviewed case.

[EntailLab](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/entaillab) lets reviewers compare a source document with extracted facts or a verbalized logic program. They mark individual claims and link them to passages that support or contradict them. We used EntailLab in DeonticBench to review 30 decisions of the USCIS Administrative Appeals Office (AAO). This repository contains the Flask application and the released annotations. [Application code and local setup](annotation_platform/)

## How the AAO annotations were made

We sampled 30 of 507 decisions, stratifying by disposition and by whether the case was classified as determinate or open-textured. The sample includes 5 accepted, 19 dismissed, and 6 remanded cases (sampling seed 20261210).

Reviewers read each complete published decision alongside the facts supplied to a model at inference time. They selected text spans, linked supported or contradictory claims to exact source passages, and marked missing, incorrect, or unsupported information. They could use natural language inference to rank candidate evidence. A case-level note records whether the facts and supplied authorities support a single disposition. Support highlights are selective.

## Research materials

| Material | Contents |
| --- | --- |
| [Annotations (JSON)](data/uscis_received_fact_review/uscis_aao_annotations.json) · [Download ZIP](https://raw.githubusercontent.com/luisedmundo354/deontic_programs/main/data/uscis_received_fact_review/uscis_aao_annotations.zip) | Both texts, 566 highlights, 208 support links, 5 contradiction links, and 30 case notes. |
| [Extraction prompt](research/uscis-aao/prompts/facts_stage1_extraction_prompt.txt) · [Verification prompt](research/uscis-aao/prompts/facts_stage2_verification_prompt.txt) | The two templates used to produce and check extracted facts. |
| [Label leakage methods and results](research/uscis-aao/label-leakage.md) | Five analyses of how well the extracted facts alone predict the disposition across the 507 cases. |

Each JSON record identifies the case and its sample position. In each text, the start offset is inclusive and the end offset is exclusive, counted in Unicode code points. A relation names the two highlight IDs it connects. The ZIP contains the same JSON.
