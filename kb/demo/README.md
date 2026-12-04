# Demo graph

A small subgraph of the MedNav guideline graph, so you can run the system end to end: neuroangiography and
vascular access, imaging guidance, CSF shunts and neuroendoscopy, and cerebrovascular surgery and
neurointervention. Notes about other procedures come back with nothing to code.

`cases/` holds the demo cases: each file is a synthetic note and the agent's recorded navigation of it, which
the server replays when you pick that case.

It is for trying the system out, not a coding reference. To run MedNav on your own graph, write it in the same
format, compile it with `mednav build-kb --graph <your folder> --out <build folder>`, and start the server
with `MEDNAV_KB_BUILD=<build folder> mednav serve`.
