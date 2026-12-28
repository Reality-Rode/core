# RealityRode workflow entry

Before starting feature work, preview the workflow with `python -m pipeline.session_hook workflow preview --task "<task>"`. For a managed v2 run, explicitly select `--workflow feature-delivery-v2`; review the preview and start it only when the selected roles, policies, paths, and communication rules fit the request. Plain-language requests and direct CLI calls use this same preview gate. Unversioned workflows keep their existing legacy behavior.
