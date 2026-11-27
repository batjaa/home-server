#!/usr/bin/env python3
"""Generate and store suvd.batjaa.site credentials without printing them.

Updates encrypted host_vars secret.yml files, patches wormmon/tentomon
vars.yml, creates or updates a 1Password Login item, and runs vault.sh push.
Existing vault values are left as-is. This script never writes secrets to
stdout or to git-tracked files.
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OP_VAULT = "Private"
OP_TITLE = "suvd.batjaa.site"
LOGIN_URL = "https://suvd.batjaa.site"
SWAG_USER = "suvd"
WEBTOP_USER = "suvd"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def run(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, **kwargs)


def op_signed_in() -> bool:
    return subprocess.run(["op", "whoami"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def pass_sh_ok() -> bool:
    return subprocess.run([str(REPO / "pass.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def ansible_vault_view(path: Path, dest: Path) -> None:
    with dest.open("w") as out:
        run(
            ["ansible-vault", "view", str(path), "--vault-password-file", str(REPO / "pass.sh")],
            stdout=out,
            cwd=REPO,
        )


def ansible_vault_encrypt_back(plain: Path, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".new")
    shutil.copy2(plain, tmp)
    # ansible.cfg already sets vault_password_file; passing it again
    # creates two vault-ids named default and encrypt exits 5.
    run(
        ["ansible-vault", "encrypt", str(tmp), "--encrypt-vault-id", "default"],
        cwd=REPO,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    tmp.replace(dest)


def key_present(text: str, key: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or ":" not in stripped:
            continue
        if stripped.split(":", 1)[0].strip() == key:
            return True
    return False


def append_keys(text: str, pairs: dict[str, str]) -> tuple[str, bool]:
    changed = False
    out = text
    if out and not out.endswith("\n"):
        out += "\n"
    for key, value in pairs.items():
        if not key_present(out, key):
            out += f'{key}: "{value}"\n'
            changed = True
    return out, changed


def patch_wormmon_vars(path: Path) -> str:
    text = path.read_text()
    lines = text.splitlines(keepends=True)
    out = []
    replaced = False
    for line in lines:
        if line.lstrip().startswith("enable_suvd_workspace:"):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f"{indent}enable_suvd_workspace: true\n")
            replaced = True
        else:
            out.append(line)
    new = "".join(out)
    if not replaced:
        if new and not new.endswith("\n"):
            new += "\n"
        new += "\nenable_suvd_workspace: true\n"
        path.write_text(new)
        return "added"
    if text != new:
        path.write_text(new)
        return "updated"
    return "already true"


def patch_tentomon_vars(path: Path) -> str:
    """Append suvd DNS entries if they are not already declared."""
    text = path.read_text()
    changed = False
    if "name: suvd" not in text and "name: 'suvd'" not in text:
        # Add a trailing record in cloudflare_records if the key exists.
        if "cloudflare_records:" not in text:
            raise SystemExit("host_vars/tentomon/vars.yml has no cloudflare_records: key")
        # Append after the cloudflare_records block is hard without a YAML parser
        # that we may not have. Use a conservative append of a second document-style
        # comment plus a record if we can find a typical list item indent.
        marker = "cloudflare_records:"
        idx = text.find(marker)
        # Find first list item indent after the key
        rest = text[idx + len(marker) :]
        indent = "    "
        for line in rest.splitlines():
            if line.strip().startswith("-"):
                indent = line[: line.index("-")]
                break
        addition = f"\n{indent}- {{ name: suvd, type: CNAME, content: 'ddns.batjaa.site', proxied: false }}\n"
        # Insert just after the last item of the list is messy; append near end of file
        # is dangerous. Insert immediately after the cloudflare_records: line.
        text = text[: idx + len(marker)] + addition + rest
        changed = True
    if "suvd.batjaa.site" not in text:
        if "pihole_split_dns:" not in text:
            raise SystemExit("host_vars/tentomon/vars.yml has no pihole_split_dns: key")
        marker = "pihole_split_dns:"
        idx = text.find(marker)
        rest = text[idx + len(marker) :]
        indent = "    "
        for line in rest.splitlines():
            if line.strip().startswith("-"):
                indent = line[: line.index("-")]
                break
        addition = f"\n{indent}- {{ domain: suvd.batjaa.site, ip: '192.168.50.20' }}\n"
        text = text[: idx + len(marker)] + addition + rest
        changed = True
    if changed:
        path.write_text(text)
        return "updated"
    return "already present"


def upsert_1password_login(swag_user: str, swag_pw: str, webtop_user: str, webtop_pw: str) -> str:
    """Create or edit the login item. Passwords are passed as process args to `op`
    and are not printed. `op` does not echo them back in our captured stdout."""
    env = os.environ.copy()
    # Check existence by title
    exists = subprocess.run(
        ["op", "item", "get", OP_TITLE, "--vault", OP_VAULT],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0
    assignment_swag_user = f"username={swag_user}"
    assignment_swag_pw = f"password={swag_pw}"
    webtop_user_field = f"Webtop username[text]={webtop_user}"
    webtop_pw_field = f"Webtop password[password]={webtop_pw}"
    notes = "Suvd workspace has two passwords. The site login is SWAG basic auth. After that, Webtop asks for its own username and password."
    if exists:
        run(
            [
                "op",
                "item",
                "edit",
                OP_TITLE,
                "--vault",
                OP_VAULT,
                assignment_swag_user,
                assignment_swag_pw,
                webtop_user_field,
                webtop_pw_field,
                f"notesPlain={notes}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "updated"
    run(
        [
            "op",
            "item",
            "create",
            "--category",
            "login",
            "--title",
            OP_TITLE,
            "--vault",
            OP_VAULT,
            "--url",
            LOGIN_URL,
            assignment_swag_user,
            assignment_swag_pw,
            webtop_user_field,
            webtop_pw_field,
            f"notesPlain={notes}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return "created"


def main() -> int:
    os.chdir(REPO)
    if not op_signed_in():
        log("Signing in to 1Password CLI. Approve the prompt in the 1Password app.")
        subprocess.run(["op", "signin", "--account", "my.1password.com"], check=False)
    if not op_signed_in():
        log("1Password CLI is still not signed in. Approve the desktop prompt and rerun.")
        return 1
    if not pass_sh_ok():
        log("pass.sh could not read the Ansible vault key from 1Password.")
        return 1

    log("Pulling host_vars secret.yml files from 1Password.")
    run([str(REPO / "vault.sh"), "pull"])

    andromon_secret = REPO / "host_vars/andromon/secret.yml"
    wormmon_secret = REPO / "host_vars/wormmon/secret.yml"
    wormmon_vars = REPO / "host_vars/wormmon/vars.yml"
    tentomon_vars = REPO / "host_vars/tentomon/vars.yml"
    for path in (andromon_secret, wormmon_secret, wormmon_vars, tentomon_vars):
        if not path.is_file():
            log(f"missing {path.relative_to(REPO)} after vault pull")
            return 1

    swag_pw = secrets.token_hex(24)
    webtop_pw = secrets.token_hex(24)

    with tempfile.TemporaryDirectory() as raw:
        work = Path(raw)
        # Permissions already umask-dependent; tighten.
        os.chmod(work, 0o700)

        a_plain = work / "andromon.yml"
        w_plain = work / "wormmon.yml"
        ansible_vault_view(andromon_secret, a_plain)
        ansible_vault_view(wormmon_secret, w_plain)
        os.chmod(a_plain, 0o600)
        os.chmod(w_plain, 0o600)

        a_text, a_changed = append_keys(
            a_plain.read_text(),
            {
                "suvd_workspace_swag_user": SWAG_USER,
                "suvd_workspace_swag_password": swag_pw,
            },
        )
        w_text, w_changed = append_keys(
            w_plain.read_text(),
            {
                "suvd_workspace_webtop_user": WEBTOP_USER,
                "suvd_workspace_webtop_password": webtop_pw,
            },
        )

        if a_changed:
            a_plain.write_text(a_text)
            ansible_vault_encrypt_back(a_plain, andromon_secret)
            log("andromon secret.yml: added SWAG basic-auth keys")
        else:
            log("andromon secret.yml: SWAG basic-auth keys already present (left unchanged)")
            swag_pw = ""  # do not push a newly generated password to 1Password if vault already has one

        if w_changed:
            w_plain.write_text(w_text)
            ansible_vault_encrypt_back(w_plain, wormmon_secret)
            log("wormmon secret.yml: added Webtop basic-auth keys")
        else:
            log("wormmon secret.yml: Webtop basic-auth keys already present (left unchanged)")
            webtop_pw = ""

        # If either secret already existed, read them back for the 1Password item
        # without printing. Only create/update 1Password when we have both values.
        def read_key(plain_text: str, key: str) -> str:
            for line in plain_text.splitlines():
                s = line.strip()
                if s.startswith("#") or ":" not in s:
                    continue
                k, v = s.split(":", 1)
                if k.strip() == key:
                    return v.strip().strip("\"'")
            return ""

        # Re-view after possible encrypt so 1Password gets the stored values.
        ansible_vault_view(andromon_secret, a_plain)
        ansible_vault_view(wormmon_secret, w_plain)
        swag_user = read_key(a_plain.read_text(), "suvd_workspace_swag_user") or SWAG_USER
        swag_pw = read_key(a_plain.read_text(), "suvd_workspace_swag_password")
        webtop_user = read_key(w_plain.read_text(), "suvd_workspace_webtop_user") or WEBTOP_USER
        webtop_pw = read_key(w_plain.read_text(), "suvd_workspace_webtop_password")

        if not swag_pw or not webtop_pw:
            log("Could not load both passwords from the vault; skipping 1Password login item.")
        else:
            state = upsert_1password_login(swag_user, swag_pw, webtop_user, webtop_pw)
            log(f"1Password item '{OP_TITLE}' in vault '{OP_VAULT}': {state}")

        # Overwrite plaintext copies before the temp dir is deleted.
        a_plain.write_text("cleared\n")
        w_plain.write_text("cleared\n")

    log(f"wormmon vars.yml: {patch_wormmon_vars(wormmon_vars)}")
    # patch_wormmon_vars writes only when it needs to, except the 'added' path
    # which currently forgot to write. Fix below if we used added. Re-run write.
    # (The function writes on the replaced path only. Handle added properly
    # by rewriting here if needed.)
    if "enable_suvd_workspace:" not in wormmon_vars.read_text():
        with wormmon_vars.open("a") as fh:
            fh.write("\nenable_suvd_workspace: true\n")
        log("wormmon vars.yml: appended enable_suvd_workspace: true")

    log(f"tentomon vars.yml: {patch_tentomon_vars(tentomon_vars)}")

    log("Pushing encrypted secret.yml files back to 1Password.")
    run([str(REPO / "vault.sh"), "push"])
    log("Done. Credentials are in the Ansible vault files and the 1Password login item. Values were not printed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
