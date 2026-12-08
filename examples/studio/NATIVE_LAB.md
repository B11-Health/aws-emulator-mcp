# Native Lab View (Studio v0.5)

Studio can now inspect a newly generated native emulator report without
promoting its claims into the historical ecosystem registry. This feature
does not install or execute the emulator through the dashboard or chat.

## Observed experiment

On the development host, the pinned native emulator 1.0.322 and cached
Boto3/Botocore 1.44.20 executed the existing stream_readback contract in
a disposable Linux network/PID namespace. The report in native-lab/
records three ordered synthetic Kinesis records, exact payload digests
and matching sequence/partition receipts, a nonexistent-stream negative
control, 11 assertions, 19 API calls, scoped cleanup and owned-emulator
exit code 0. Elapsed report time: 3.942 seconds. No real AWS was used.

Run: ecosys-7317f507c3fc4ce298699ade
SHA-256: 0f9ea093802ea4e2742cc5ca6d3d3c792b5a48b6ce7a1afb322ae2085a4bd4c1

This is a new observed run of an existing contract, not new AWS API
coverage, general Kinesis support, or independent execution attestation.

![Native Lab View](preview-native-lab.png)

## Developer workflow

1. On the specific native development host, reproduce the fixed stream
   experiment using the pinned emulator, SDK and namespace setup described
   in [the analytics lab](../analytics-lab/README.md). Use a fresh evidence
   directory; never modify the historical registry. The old runner has
   host-specific paths and is not a general cross-platform installer.
2. Run the local import command with the existing private Studio state
   database and the specific completed report:

       python -B scripts/studio_lab.py --state /path/to/private/command.sqlite --import-report /path/to/report.json

   The CLI creates a sibling lab-runs directory and refuses overwrite.
   The dashboard cannot import arbitrary files or launch shell commands.
3. Start Studio with that state and select Native lab. Inspect the
   assertions, recorded call trace, scoped cleanup and SHA-256 fingerprint.
4. A trusted local MCP client using the updated studio_chat_mcp.py can
   invoke studio_lab_runs to retrieve the same imported results.

The report verifier pins the three reviewed source files and historical
reference bytes, checks the report schema and fixed assertions, allows
dynamic sequence IDs and bounded polling, requires the exact negative
control and scoped teardown, and reports invalid imported files as HOLD.
It compares recorded content, not the causal provenance of the SDK
responses. Local file permissions and the trusted checkout remain the
boundary. Failed raw experiments should be retained separately; the
importer accepts only complete passing stream_readback reports. Current
health, AWS compatibility, general execution and deployment are unverified.

## Preview distribution

This update is in the source branch. The downloadable v0.4 ZIP from the
distribution branch is unchanged. A new portable archive and actual
ChatGPT tunnel/plugin install are not part of this milestone.

Tests:

    python -B -m unittest discover -s tests -p test_studio_lab.py

The live local browser and stdio MCP checks read the new imported report.
See native-lab/browser-qa.json. The browser checks cover the new page at
320, 390, 768, 1024 and 1440 pixels, not a complete accessibility audit.
