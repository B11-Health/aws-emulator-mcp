"""Launch a trusted local application with the native emulator's SDK settings."""
import os
import sys
from xml.etree.ElementTree import ParseError

from aws_emulator_mcp import server


def child_environment():
    # This signed call uses the emulator CA and its generated credentials.
    try:
        account = server.identity().get("Account")
    except (server.LocalError, OSError, ValueError, ParseError) as exc:
        raise server.LocalError("Local STS check failed. Run emulator_doctor on the native MCP.") from exc
    if account != "000000000000":
        raise server.LocalError("Local STS returned an unexpected account.")

    access, secret, token = server.emulator_keys()
    ca_path = str(server.CREDDIR / "ca.pem")
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("AWS_")}
    env.update(
        AWS_ACCESS_KEY_ID=access, AWS_SECRET_ACCESS_KEY=secret,
        AWS_REGION=server.REGION, AWS_DEFAULT_REGION=server.REGION,
        AWS_ENDPOINT_URL=server.ENDPOINT, AWS_CA_BUNDLE=ca_path,
        NODE_EXTRA_CA_CERTS=ca_path, AWS_EC2_METADATA_DISABLED="true",
        AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull,
    )
    if token:
        env["AWS_SESSION_TOKEN"] = token
    exclusions = [env.get("no_proxy", ""), env.get("NO_PROXY", ""), "127.0.0.1", "localhost"]
    env["no_proxy"] = env["NO_PROXY"] = ",".join(filter(None, exclusions))
    return env


def run(command):
    if not command:
        print("Usage: aws-emulator-mcp-cli sdk-run -- PROGRAM [ARGS...]", file=sys.stderr)
        return 2
    if sys.platform != "linux" or os.environ.get("AWS_EMULATOR_MCP_ISOLATED_LAB") == "1":
        print("Run sdk-run on the native Linux or WSL host that owns the emulator.", file=sys.stderr)
        return 2
    try:
        env = child_environment()
    except (server.LocalError, OSError, ValueError) as exc:
        print(f"sdk-run: {exc}", file=sys.stderr)
        return 1
    try:
        # The app owns this process, its stdio and signals. No shell or profile edits.
        os.execvpe(command[0], command, env)
    except FileNotFoundError:
        print(f"sdk-run: executable not found: {command[0]}", file=sys.stderr)
        return 127
    except OSError as exc:
        print(f"sdk-run: cannot launch {command[0]}: {exc.strerror}", file=sys.stderr)
        return 126
