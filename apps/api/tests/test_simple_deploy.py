"""Single-slot Production deploy contract (offline, no Production contact).

The script is executed only against temporary files and fake `docker`/`curl`
binaries: no registry, GitHub, daemon, host, secret file, or Production stack is
touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY_SCRIPT = REPO_ROOT / "infra" / "deploy" / "scripts" / "deploy.sh"
BASH = shutil.which("bash") or "/bin/bash"

SECRET_NAMES = (
    "postgres_password",
    "database_url",
    "migration_database_url",
    "session_secret",
    "owner_password",
    "parsina_password",
)
REVISION = "a" * 40
PREVIOUS_VERSION = "1.2.2"
CHECK_AT_HEAD = "migrate: database already at head"
CHECK_PENDING = "migrate: migrations pending"


def _code() -> str:
    script = DEPLOY_SCRIPT.read_text(encoding="utf-8")
    return "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))


def _release_json(
    tag: str = "v1.2.3",
    *,
    draft: bool = False,
    prerelease: bool = False,
    commit: str = REVISION,
) -> str:
    return json.dumps(
        {
            "tag_name": tag,
            "draft": draft,
            "prerelease": prerelease,
            "target_commitish": commit,
        }
    )


def _fixture(tmp_path: Path, *, scheme: str = "http") -> dict[str, str]:
    compose = tmp_path / "compose.production.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    env_file = tmp_path / "production.env"
    env_file.write_text(
        "\n".join(
            [
                "CHARSOOQ_PROXY_BIND_IP=192.0.2.10",
                "CHARSOOQ_SITE_HOST=charsooq.example.test",
                "CHARSOOQ_EDGE_SUBNET=192.0.2.0/28",
                "CHARSOOQ_WEB_EDGE_IP=192.0.2.11",
                f"CHARSOOQ_PUBLIC_SCHEME={scheme}",
                "CHAHARSOQ_API_REPO=ghcr.io/example/chaharsooq-api",
                "CHAHARSOQ_WEB_REPO=ghcr.io/example/chaharsooq-web",
                "CHARSOOQ_GITHUB_REPO=Amir83Nasr/ChaharSooq",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    secret_dir = tmp_path / "secrets"
    secret_dir.mkdir(exist_ok=True)
    for name in SECRET_NAMES:
        secret = secret_dir / name
        if secret.exists():
            secret.chmod(0o600)
        secret.write_text("placeholder", encoding="utf-8")
        secret.chmod(0o400)

    env = os.environ.copy()
    env.update(
        {
            "CHARSOOQ_COMPOSE_FILE": str(compose),
            "CHARSOOQ_ENV_FILE": str(env_file),
            "CHARSOOQ_SECRETS_DIR": str(secret_dir),
            "CHARSOOQ_DEPLOY_LOCK_FILE": str(tmp_path / "deploy.lock"),
            "GITHUB_TOKEN": "",
            "NO_COLOR": "1",
            "PATH": "",  # no docker/curl available unless a test installs fakes
        }
    )
    return env


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed interpreter, no shell
        [BASH, str(DEPLOY_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def _fake_bin(
    tmp_path: Path,
    env: dict[str, str],
    *,
    digest: str = "",
    api_digest: str = "",
    web_digest: str = "",
    api_version: str = "1.2.3",
    web_version: str | None = None,
    api_revision: str = REVISION,
    web_revision: str | None = None,
    pretty: bool = False,
    release_json: str | None = None,
    migration_pending: bool = False,
    migration_check_fails: bool = False,
    migration_check_unsupported: bool = False,
    previous_version: str = PREVIOUS_VERSION,
    cluster_major: str = "19",
    db_image: str = "postgres:19.0-trixie",
    api_state: str = "healthy",
    local_images: tuple[str, ...] = (),
    lock_held: bool = False,
    backup_fails: bool = False,
    backup_plan_id: str = "4242",
) -> tuple[Path, Path]:
    """Install fake docker/curl. The docker fake answers digest lookups, OCI
    label reads, container state, the cluster-version guard, and the migration
    check used to avoid a redundant upgrade run."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker_log = tmp_path / "docker.log"
    curl_log = tmp_path / "curl.log"
    web_version = web_version or api_version
    web_revision = web_revision or api_revision
    default_digest = digest or "sha256:" + "1" * 64
    answer_api_digest = api_digest or default_digest
    answer_web_digest = web_digest or default_digest
    release = release_json if release_json is not None else _release_json()
    check_message = CHECK_PENDING if migration_pending else CHECK_AT_HEAD
    compose_json = json.dumps({"services": {"db": {"image": db_image}}})
    image_lines: list[str] = []
    if local_images:

        def quoted(references: list[str]) -> str:
            return " ".join(f'"{reference}"' for reference in references)

        def entry_id(reference: str) -> str:
            tag = reference.rsplit(":", 1)[-1]
            if tag in {api_version, web_version}:
                return "keep-id"
            return f"old-{tag}-id"

        api_refs = [ref for ref in local_images if "chaharsooq-api" in ref]
        web_refs = [ref for ref in local_images if "chaharsooq-web" in ref]
        api_tags = [ref.rsplit(":", 1)[-1] for ref in api_refs]
        web_tags = [ref.rsplit(":", 1)[-1] for ref in web_refs]
        api_tag_pairs = " ".join(
            f'"{tag}" "{entry_id(ref)}"' for ref, tag in zip(api_refs, api_tags, strict=True)
        )
        web_tag_pairs = " ".join(
            f'"{tag}" "{entry_id(ref)}"' for ref, tag in zip(web_refs, web_tags, strict=True)
        )
        image_lines = [
            '  *"image ls"*)',
            '    case "$*" in',
            '      *"{{.Tag}}"*)',
            '        case "$*" in',
            f"          *chaharsooq-api*) printf '%s\\t%s\\n' {api_tag_pairs} ;;",
            f"          *) printf '%s\\t%s\\n' {web_tag_pairs} ;;",
            "        esac",
            "        ;;",
            "      *chaharsooq-api*)",
            f'        printf "%s\\n" {quoted(api_refs)}',
            "        ;;",
            "      *)",
            f'        printf "%s\\n" {quoted(web_refs)}',
            "        ;;",
            "    esac",
            "    ;;",
        ]

    def label_json(version: str, revision: str) -> str:
        labels = {
            "org.opencontainers.image.version": version,
            "org.opencontainers.image.revision": revision,
        }
        if pretty:
            return json.dumps({"config": {"Labels": labels}}, indent=2)
        return (
            '{"config":{"Labels":{'
            f'"org.opencontainers.image.version":"{version}",'
            f'"org.opencontainers.image.revision":"{revision}"'
            "}}}"
        )

    if migration_check_unsupported:
        check_branch = '    printf "%s\\n" "usage: migrate.py [--check]" >&2; exit 1'
    elif migration_check_fails:
        check_branch = '    printf "%s\\n" "migrate: check failed" >&2; exit 1'
    else:
        check_branch = f'    printf "%s\\n" "{check_message}"'
    backup_lines = (
        ['  *"backup_cli.py queue-backup"*)', "    exit 1", "    ;;"]
        if backup_fails
        else [
            '  *"backup_cli.py queue-backup"*)',
            '    printf "%s\\n" "4242"',
            "    ;;",
            '  *"backup_cli.py run-once"*)',
            "    exit 0",
            "    ;;",
            '  *"backup_cli.py plan --json"*)',
            f"    printf '%s\\n' '{{\"last_completed\": {{\"id\": {backup_plan_id}}}}}'",
            "    ;;",
        ]
    )
    docker = bin_dir / "docker"
    docker.write_text(
        "\n".join(
            [
                "#!/bin/sh",
                f'printf "%s\\n" "$*" >> "{docker_log}"',
                'case "$*" in',
                f"  *\"config --format json\"*) printf '%s\\n' '{compose_json}' ;;",
                f'  *"--entrypoint sh db"*) printf "%s\\n" "{cluster_major}" ;;',
                '  *" imagetools inspect "*)',
                '    case "$*" in',
                '      *"{{json .Image}}"*)',
                '        case "$*" in',
                "          *chaharsooq-web*)",
                f"            printf '%s\\n' '{label_json(web_version, web_revision)}'",
                "            ;;",
                "          *)",
                f"            printf '%s\\n' '{label_json(api_version, api_revision)}'",
                "            ;;",
                "        esac",
                "        ;;",
                "      *)",
                '        case "$*" in',
                "          *chaharsooq-api*)",
                f'            printf "%s\\n" "{answer_api_digest}"',
                "            ;;",
                "          *)",
                f'            printf "%s\\n" "{answer_web_digest}"',
                "            ;;",
                "        esac",
                "        ;;",
                "    esac",
                "    ;;",
                *image_lines,
                '  *"image inspect "*"RepoDigests"*)',
                '    ref="$(printf "%s\\n" "$*" | awk \'{print $3}\')"',
                '    repo="${ref%:*}"',
                '    case "$*" in',
                '      *chaharsooq-api*) printf "%s@%s\\n" "$repo" "' + answer_api_digest + '" ;;',
                '      *) printf "%s@%s\\n" "$repo" "' + answer_web_digest + '" ;;',
                "    esac",
                "    ;;",
                '  *"image inspect "*"{{.Id}}"*) printf "%s\\n" "keep-id" ;;',
                '  *"migrate.py --check"*)',
                check_branch,
                "    ;;",
                "  inspect*--format*)",
                '    case "$*" in',
                '      *".State.Health"*)',
                '        case "$*" in',
                f'          *fake-api-id*) printf "%s\\n" "{api_state}" ;;',
                '          *) printf "%s\\n" "healthy" ;;',
                "        esac",
                "        ;;",
                '      *"org.opencontainers.image.version"*)',
                f'        printf "%s\\n" "{previous_version}" ;;',
                "      *) exit 0 ;;",
                "    esac",
                "    ;;",
                '  *" ps "*)',
                '    case "$*" in',
                '      *"ps -q caddy"*) printf "%s\\n" fake-caddy-id ;;',
                '      *"ps -q api"*) printf "%s\\n" fake-api-id ;;',
                '      *) printf "%s\\n" fake-service-id ;;',
                "    esac",
                "    ;;",
                *backup_lines,
                "esac",
                "exit 0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    curl = bin_dir / "curl"
    curl.write_text(
        "\n".join(
            [
                "#!/bin/sh",
                f'printf "%s\\n" "$*" >> "{curl_log}"',
                'case "$*" in',
                f"  *\"api.github.com/repos/\"*) printf '%s\\n' '{release}' ;;",
                "esac",
                "exit 0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # The health gate retries for up to 90s. These tests assert the outcome,
    # not the wall clock, so the retry delay is a no-op in the fake PATH.
    sleep = bin_dir / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    sleep.chmod(0o755)
    # The deploy lock is exercised by its own test; the default fake always
    # acquires it so the rest of the flow can run offline.
    flock = bin_dir / "flock"
    flock.write_text("#!/bin/sh\nexit 0\n" if not lock_held else "#!/bin/sh\nexit 1\n")
    flock.chmod(0o755)
    docker.chmod(0o755)
    curl.chmod(0o755)
    env["PATH"] = f"{bin_dir}:{os.environ.get('PATH', '')}"
    return docker_log, curl_log


def test_the_script_is_valid_bash() -> None:
    result = subprocess.run([BASH, "-n", str(DEPLOY_SCRIPT)], capture_output=True, text=True)  # noqa: S603
    assert result.returncode == 0, result.stderr


def test_no_blue_green_or_runner_machinery_remains() -> None:
    code = _code()
    for removed in (
        "detect_active_slot",
        "write_upstream",
        "active-upstream.caddy",
        "ACTIVE_SLOT",
        "STATE_FILE",
        "--profile",
        "self-hosted",
    ):
        assert removed not in code
    assert "reverse_proxy" not in code
    assert "up -d --no-build --remove-orphans" in code
    assert "image_label" in code
    assert "different versions" in code


def test_fail_closed_before_any_change_when_a_required_value_is_missing(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["CHARSOOQ_ENV_FILE"] = str(tmp_path / "missing.env")

    result = _run([], env)

    assert result.returncode != 0
    assert "CHARSOOQ_PROXY_BIND_IP" in result.stderr


def test_fail_closed_when_the_secret_directory_is_missing(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["CHARSOOQ_SECRETS_DIR"] = str(tmp_path / "missing-secrets")

    result = _run([], env)

    assert result.returncode != 0
    assert "secret directory not found" in result.stderr


def test_the_script_never_reads_or_prints_a_secret() -> None:
    code = _code()
    # The names may appear for the mode check, but no line that touches a
    # secret path may open or echo its contents.
    assert "verify_secret_modes" in code
    for line in code.splitlines():
        if "$secret_dir" not in line and "$file" not in line:
            continue
        for command in ("cat ", "sed ", "awk ", "head ", "tail ", "base64 ", "echo ", "printf "):
            assert command not in line, line


def test_fail_closed_when_a_tag_cannot_be_resolved_to_a_digest(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, digest="not-a-digest")

    result = _run(["v1.2.3"], env)

    assert result.returncode != 0
    assert "cannot resolve a digest" in result.stderr


def test_a_concurrent_deploy_is_refused_by_the_lock(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, lock_held=True)

    result = _run([], env)

    assert result.returncode != 0
    assert "another deployment is already running" in result.stderr


def test_an_unwritable_deploy_lock_fails_closed(tmp_path: Path) -> None:
    """Silently using a second lock path would defeat the single-deploy guarantee."""
    env = _fixture(tmp_path)
    env["CHARSOOQ_DEPLOY_LOCK_FILE"] = "/proc/charsooq/deploy.lock"
    _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode != 0
    assert "cannot open the deploy lock" in result.stderr


def test_secret_files_must_be_owner_only(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env)
    (Path(env["CHARSOOQ_SECRETS_DIR"]) / "database_url").chmod(0o644)

    result = _run([], env)

    assert result.returncode != 0
    assert "has mode 644" in result.stderr


def test_a_missing_secret_file_fails_before_any_change(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env)
    (Path(env["CHARSOOQ_SECRETS_DIR"]) / "owner_password").unlink()

    result = _run([], env)

    assert result.returncode != 0
    assert "secret file missing" in result.stderr


def test_pending_migrations_take_a_backup_before_migrating(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_pending=True)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    lines = docker_log.read_text().splitlines()
    backup_at = next(i for i, line in enumerate(lines) if "backup_cli.py queue-backup" in line)
    migrate_at = next(i for i, line in enumerate(lines) if line.endswith("run --rm migrate"))
    assert backup_at < migrate_at
    assert "pre-migration backup 4242 completed" in result.stdout


def test_pending_migrations_stop_when_the_backup_cannot_be_queued(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_pending=True, backup_fails=True)

    result = _run([], env)

    assert result.returncode != 0
    assert "cannot queue a pre-migration backup" in result.stderr
    assert not any(
        line.endswith("run --rm migrate") for line in docker_log.read_text().splitlines()
    )


def test_pending_migrations_stop_when_the_backup_never_completes(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_pending=True, backup_plan_id="9999")

    result = _run([], env)

    assert result.returncode != 0
    assert "did not complete" in result.stderr
    assert not any(
        line.endswith("run --rm migrate") for line in docker_log.read_text().splitlines()
    )


def test_unbacked_migration_override_skips_the_backup(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["CHARSOOQ_ALLOW_UNBACKED_MIGRATION"] = "1"
    docker_log, _ = _fake_bin(tmp_path, env, migration_pending=True, backup_fails=True)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "skipping the pre-migration backup" in result.stdout
    assert not any("backup_cli.py" in line for line in docker_log.read_text().splitlines())


def test_https_requires_a_secure_session_cookie(tmp_path: Path) -> None:
    env = _fixture(tmp_path, scheme="https")
    env["CHARSOOQ_SESSION_COOKIE_SECURE"] = "false"

    result = _run([], env)

    assert result.returncode != 0
    assert "SESSION_COOKIE_SECURE must be true" in result.stderr


def test_http_refuses_a_secure_session_cookie(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env["CHARSOOQ_SESSION_COOKIE_SECURE"] = "true"

    result = _run([], env)

    assert result.returncode != 0
    assert "SESSION_COOKIE_SECURE must be false" in result.stderr


def test_https_with_a_secure_cookie_proceeds(tmp_path: Path) -> None:
    env = _fixture(tmp_path, scheme="https")
    env["CHARSOOQ_SESSION_COOKIE_SECURE"] = "true"
    _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode == 0, result.stderr


def test_cluster_major_mismatch_stops_the_deploy_before_any_change(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, curl_log = _fake_bin(tmp_path, env, cluster_major="18")

    result = _run(["v1.2.3"], env)

    assert result.returncode != 0
    assert "cluster is PostgreSQL 18 but the image is postgres:19.0-trixie" in result.stderr
    commands = docker_log.read_text()
    assert "/var/lib/postgresql/19/docker/PG_VERSION" in commands
    assert "pull api web" not in commands
    assert "up -d --no-build --remove-orphans" not in commands
    assert not curl_log.exists()


def test_missing_cluster_stops_the_deploy(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, cluster_major="")

    result = _run([], env)

    assert result.returncode != 0
    assert "no PostgreSQL 19 cluster in the pgdata volume" in result.stderr


def test_no_argument_uses_the_newest_published_github_release(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, curl_log = _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "releases/latest" in curl_log.read_text()
    commands = docker_log.read_text()
    assert "chaharsooq-api:1.2.3" in commands
    assert "chaharsooq-web:1.2.3" in commands
    assert ":latest" not in commands
    assert "Release     v1.2.3 (" + REVISION + ")" in result.stdout
    assert "deployment complete (1.2.3)" in result.stdout


def test_a_tag_deploy_fetches_that_release_and_runs_the_ordered_flow(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, curl_log = _fake_bin(tmp_path, env)

    result = _run(["v1.2.3"], env)

    assert result.returncode == 0, result.stderr + result.stdout
    commands = docker_log.read_text()
    assert "releases/tags/v1.2.3" in curl_log.read_text()
    assert "chaharsooq-api:1.2.3" in commands
    assert "chaharsooq-web:1.2.3" in commands
    assert ":v1.2.3" not in commands
    digest = "sha256:" + "1" * 64
    assert "ghcr.io/example/chaharsooq-api@" + digest in result.stdout
    assert "ghcr.io/example/chaharsooq-web@" + digest in result.stdout

    pull = commands.index("pull api web")
    provision = commands.index("run --rm provision")
    check = commands.index("migrate.py --check")
    up = commands.index("up -d --no-build --remove-orphans")
    assert pull < provision < check < up
    assert "kill --signal=USR1 fake-caddy-id" in commands

    probes = curl_log.read_text()
    for endpoint in ("/api/v1/health", "/api/v1/ready", "/login"):
        assert endpoint in probes


def test_explicit_digest_deploy_skips_github_and_tag_resolution(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    api_digest = "sha256:" + "a" * 64
    web_digest = "sha256:" + "b" * 64
    docker_log, curl_log = _fake_bin(tmp_path, env, api_digest=api_digest, web_digest=web_digest)
    api = "ghcr.io/example/chaharsooq-api@" + api_digest
    web = "ghcr.io/example/chaharsooq-web@" + web_digest

    result = _run([api, web], env)

    assert result.returncode == 0, result.stderr + result.stdout
    commands = docker_log.read_text()
    assert "imagetools inspect" in commands  # label check only, no digest lookup
    assert ":latest" not in commands
    assert "api.github.com" not in curl_log.read_text()
    assert "GitHub release discovery skipped" in result.stdout
    assert api in result.stdout
    assert web in result.stdout


def test_mixed_release_is_rejected_before_any_change(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, web_version="9.9.9")

    result = _run([], env)

    assert result.returncode != 0
    assert "different versions ('1.2.3' vs '9.9.9')" in result.stderr
    commands = docker_log.read_text()
    assert "pull api web" not in commands
    assert "up -d" not in commands


def test_image_version_must_match_the_github_release(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, api_version="9.9.9", web_version="9.9.9")

    result = _run([], env)

    assert result.returncode != 0
    assert "does not match GitHub release v1.2.3" in result.stderr


def test_image_commit_must_match_the_release_commit(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, release_json=_release_json(commit="b" * 40))

    result = _run([], env)

    assert result.returncode != 0
    assert "does not match release commit" in result.stderr
    assert "pull api web" not in docker_log.read_text()


def test_draft_and_prerelease_releases_are_rejected(tmp_path: Path) -> None:
    for draft, prerelease in ((True, False), (False, True)):
        env = _fixture(tmp_path)
        release = _release_json(draft=draft, prerelease=prerelease)
        docker_log, _ = _fake_bin(tmp_path, env, release_json=release)

        result = _run([], env)

        assert result.returncode != 0
        assert "release v1.2.3 is" in result.stderr
        commands = docker_log.read_text() if docker_log.exists() else ""
        assert "pull api web" not in commands


def test_invalid_release_tag_is_rejected(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, release_json=_release_json(tag="release-123"))

    result = _run([], env)

    assert result.returncode != 0
    assert "unexpected release tag 'release-123'" in result.stderr


def test_missing_github_repo_reads_release_body_and_fails_without_digests(
    tmp_path: Path,
) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env)
    env_file = Path(env["CHARSOOQ_ENV_FILE"])
    original = env_file.read_text(encoding="utf-8")
    env_file.write_text(
        original.replace("CHARSOOQ_GITHUB_REPO=", "CHARSOOQ_GITHUB_REPO_UNUSED="),
        encoding="utf-8",
    )

    result = _run([], env)

    assert result.returncode != 0
    assert "release body has no CHAHARSOQ_API_IMAGE digest" in result.stderr
    assert "reading digests from the newest published release" in result.stdout


def test_release_body_digests_are_used_without_repo_or_env_refs(tmp_path: Path) -> None:
    """`make prod-deploy VERSION=vX.Y.Z` works with only network values in env."""
    env = _fixture(tmp_path)
    docker_log, curl_log = _fake_bin(tmp_path, env)
    env_file = Path(env["CHARSOOQ_ENV_FILE"])
    original = env_file.read_text(encoding="utf-8")
    env_file.write_text(
        original.replace("CHARSOOQ_GITHUB_REPO=", "CHARSOOQ_GITHUB_REPO_UNUSED="),
        encoding="utf-8",
    )
    api_digest = "sha256:" + "a" * 64
    web_digest = "sha256:" + "b" * 64
    api = "ghcr.io/amir83nasr/chaharsooq-api@" + api_digest
    web = "ghcr.io/amir83nasr/chaharsooq-web@" + web_digest
    release = _release_json()
    import json as _json

    body = (
        "ChaharSooq release v1.2.3.\n\n"
        f'export CHAHARSOQ_API_IMAGE="{api}"\n'
        f'export CHAHARSOQ_WEB_IMAGE="{web}"\n'
    )
    release = _json.dumps({**_json.loads(release), "body": body})
    import shutil as _shutil

    # reinstall the fake with the richer release body
    bin_dir = tmp_path / "bin"
    _shutil.rmtree(bin_dir)
    _, curl_log = _fake_bin(
        tmp_path,
        env,
        release_json=release,
        api_digest=api_digest,
        web_digest=web_digest,
    )

    result = _run(["v1.2.3"], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "digest-pinned image references from the release body" in result.stdout
    assert api in result.stdout
    assert web in result.stdout
    assert "releases/tags/v1.2.3" in curl_log.read_text()


def test_env_file_digests_work_without_github_discovery(tmp_path: Path) -> None:
    """A host without GitHub access can pin both digests in the env file."""
    env = _fixture(tmp_path)
    api_digest = "sha256:" + "a" * 64
    web_digest = "sha256:" + "b" * 64
    docker_log, curl_log = _fake_bin(tmp_path, env, api_digest=api_digest, web_digest=web_digest)
    env_file = Path(env["CHARSOOQ_ENV_FILE"])
    original = env_file.read_text(encoding="utf-8")
    api = "ghcr.io/example/chaharsooq-api@" + api_digest
    web = "ghcr.io/example/chaharsooq-web@" + web_digest
    env_file.write_text(
        original.replace("CHARSOOQ_GITHUB_REPO=", "CHARSOOQ_GITHUB_REPO_UNUSED=")
        + f"CHAHARSOQ_API_IMAGE={api}\nCHAHARSOQ_WEB_IMAGE={web}\n",
        encoding="utf-8",
    )

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "digest-pinned image references" in result.stdout
    assert "api.github.com" not in curl_log.read_text()
    assert api in result.stdout
    assert web in result.stdout
    assert "pull api web" in docker_log.read_text()


def test_label_reading_tolerates_formatted_json(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, pretty=True, api_version="1.2.3", web_version="1.2.3")

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "Release     v1.2.3 (" + REVISION + ")" in result.stdout


def test_up_to_date_database_skips_the_migration_run(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    lines = docker_log.read_text().splitlines()
    assert sum("migrate.py --check" in line for line in lines) == 1
    assert not any(line.endswith("run --rm migrate") for line in lines)
    assert not any("backup_cli.py" in line for line in lines)
    assert "(skip) database already at head" in result.stdout
    assert "Database    already at head" in result.stdout


def test_pending_migrations_are_applied_before_the_api_starts(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_pending=True)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    lines = docker_log.read_text().splitlines()
    apply_lines = [index for index, line in enumerate(lines) if line.endswith("run --rm migrate")]
    assert len(apply_lines) == 1
    check_line = next(index for index, line in enumerate(lines) if "migrate.py --check" in line)
    up_line = next(index for index, line in enumerate(lines) if "up -d --no-build" in line)
    assert check_line < apply_lines[0] < up_line
    assert "applying pending migrations" in result.stdout
    assert "Database    applied" in result.stdout


def test_migration_check_failure_stops_before_starting_services(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_check_fails=True)

    result = _run([], env)

    assert result.returncode != 0
    assert "migration check failed" in result.stderr
    assert "up -d" not in docker_log.read_text()


def test_older_image_without_check_flag_still_deploys(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, migration_check_unsupported=True)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "no --check support" in result.stdout
    lines = docker_log.read_text().splitlines()
    assert any(line.endswith("run --rm migrate") for line in lines)
    assert "Database    checked by runner" in result.stdout


def test_progress_and_completion_report_services_health_and_rollback(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, previous_version=PREVIOUS_VERSION)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    for marker in (
        "[1/10]",
        "[10/10]",
        "Deployment summary",
        "db=healthy",
        "api=healthy",
        "web=healthy",
        "caddy=healthy",
        "/api/v1/ready ok",
        "All services are up and every health probe passed",
        "./infra/deploy/scripts/deploy.sh v1.2.2",
        "code-only rollback is NOT sufficient",
    ):
        assert marker in result.stdout


def test_cluster_major_mismatch_points_to_the_cutover_runbook(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env, cluster_major="18")

    result = _run([], env)

    assert result.returncode != 0
    assert "pg19_cutover.sh" in result.stderr
    assert "pg_upgrade_drill.sh" in result.stderr
    assert "pull api web" not in docker_log.read_text()


def test_cluster_major_is_rechecked_before_starting_services(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    marker_reads = [line for line in docker_log.read_text().splitlines() if "PG_VERSION" in line]
    assert len(marker_reads) == 2
    up_line = next(
        index
        for index, line in enumerate(docker_log.read_text().splitlines())
        if "up -d --no-build" in line
    )
    assert all(
        index < up_line
        for index, line in enumerate(docker_log.read_text().splitlines())
        if "PG_VERSION" in line
    )


def test_api_must_report_healthy_not_just_running(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, api_state="running")

    result = _run([], env)

    assert result.returncode != 0
    assert "health verification failed" in result.stderr


def test_digest_args_are_exported_before_compose_config(tmp_path: Path) -> None:
    """The watch agent passes digests as args; compose interpolation in step 2
    must see them before the step-3 validation assigns them."""
    env = _fixture(tmp_path)
    api_digest = "sha256:" + "a" * 64
    web_digest = "sha256:" + "b" * 64
    docker_log, _ = _fake_bin(tmp_path, env, api_digest=api_digest, web_digest=web_digest)
    bin_dir = tmp_path / "bin"
    docker = bin_dir / "docker"
    original = docker.read_text(encoding="utf-8")
    docker.write_text(
        original.replace(
            '  *"config --format json"*) printf',
            '  *"config --format json"*) '
            '[ -n "${CHAHARSOQ_API_IMAGE:-}" ] && '
            '[ -n "${CHAHARSOQ_WEB_IMAGE:-}" ] || exit 42; printf',
        ),
        encoding="utf-8",
    )

    api = "ghcr.io/example/chaharsooq-api@" + api_digest
    web = "ghcr.io/example/chaharsooq-web@" + web_digest
    result = _run([api, web], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "compose file not found" not in result.stderr


def test_stopped_legacy_containers_are_removed_after_starting(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(tmp_path, env)

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    commands = docker_log.read_text()
    assert "ps -aq --filter name=^/charsooq-production-" in commands
    assert "status=exited" in commands


def test_rollback_tag_is_normalized_when_the_label_already_has_the_v_prefix(
    tmp_path: Path,
) -> None:
    env = _fixture(tmp_path)
    _fake_bin(tmp_path, env, previous_version="v1.2.2")

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "./infra/deploy/scripts/deploy.sh v1.2.2" in result.stdout
    assert "vv1.2.2" not in result.stdout


def test_the_deployed_images_use_version_tags_and_older_images_are_removed(
    tmp_path: Path,
) -> None:
    env = _fixture(tmp_path)
    docker_log, _ = _fake_bin(
        tmp_path,
        env,
        local_images=(
            "ghcr.io/example/chaharsooq-api:1.2.3",
            "ghcr.io/example/chaharsooq-api:1.2.2",
            "ghcr.io/example/chaharsooq-web:<none>",
            "ghcr.io/example/chaharsooq-web:1.2.1",
        ),
    )

    result = _run([], env)

    assert result.returncode == 0, result.stderr + result.stdout
    commands = docker_log.read_text().splitlines()
    joined = "\n".join(commands)
    assert "chaharsooq-api:1.2.3" in result.stdout
    assert "chaharsooq-web:1.2.3" in result.stdout
    assert "tag ghcr.io/example" not in joined
    assert "rmi ghcr.io/example/chaharsooq-api:1.2.2" in commands
    assert "rmi ghcr.io/example/chaharsooq-web:1.2.1" in commands
    assert "rmi old-<none>-id" in commands
    assert "rmi ghcr.io/example/chaharsooq-api:1.2.3" not in commands
    assert "rmi ghcr.io/example/chaharsooq-web:1.2.3" not in commands
    assert "image prune -f --filter label=org.opencontainers.image.version" in joined

    pull = next(index for index, line in enumerate(commands) if "pull api web" in line)
    up = next(
        index for index, line in enumerate(commands) if "up -d --no-build --remove-orphans" in line
    )
    remove = commands.index("rmi ghcr.io/example/chaharsooq-api:1.2.2")
    assert pull < up < remove
    assert "pulled api and web images by version tag 1.2.3" in result.stdout
    assert "removed local image references older than 1.2.3" in result.stdout
