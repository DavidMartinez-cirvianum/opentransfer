#!/usr/bin/env python3
"""Verify and explicitly restore a local OpenTransfer native backup.

No extraction of arbitrary paths, links or device nodes. Never run this on a
backup you do not trust. Application service is stopped only for an explicit
--apply --confirm-overwrite operation.
"""
import argparse
import os
import pwd
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path, PurePosixPath

TARGETS = (
    "etc/opentransfer",
    "var/lib/opentransfer/data",
    "var/lib/opentransfer/files",
)
REQUIRED = (
    "etc/opentransfer/instance.env",
    "var/lib/opentransfer/data/opentransfer.db",
)

def validated_members(tar):
    members = tar.getmembers()
    seen = set()
    total = 0
    for member in members:
        raw = member.name.rstrip("/")
        p = PurePosixPath(raw)
        if not raw or p.is_absolute() or ".." in p.parts or "." in p.parts:
            raise ValueError(f"Unsafe archive path: {member.name!r}")
        if not (member.isdir() or member.isfile()):
            raise ValueError(f"Archive contains a link or unsupported item: {member.name!r}")
        if not any(raw == target or raw.startswith(target + "/") for target in TARGETS):
            raise ValueError(f"Unexpected path in archive: {member.name!r}")
        if raw in seen:
            raise ValueError(f"Duplicate path in archive: {member.name!r}")
        seen.add(raw)
        if member.isfile():
            total += member.size
    if not set(REQUIRED).issubset(seen):
        raise ValueError("Missing essential configuration or database file")
    return members,total

def restore(archive_path, apply=False, confirm=False):
    archive_path=Path(archive_path).resolve(strict=True)
    if not archive_path.is_file():
        raise ValueError("Not a backup file")
    with tarfile.open(archive_path,"r:gz") as tar:
        members,total = validated_members(tar)
        print(f"Verified backup manifest: {len(members)} entries, {total} uncompressed bytes")
        if not apply:
            return
        if not confirm:
            raise ValueError("Restoring overwrites the live instance: pass --confirm-overwrite")
        if os.geteuid()!=0 or not Path("/etc/opentransfer/instance.env").is_file():
            raise ValueError("Restore requires root and an installed native OpenTransfer instance")
        if shutil.disk_usage("/var/backups").free < total + (256*1024**2):
            raise ValueError("Not enough free disk space to stage a safe restoration")
        with tempfile.TemporaryDirectory(prefix="ot-restore-",dir="/var/backups/opentransfer") as stage_name:
            stage=Path(stage_name)
            # Extract streams only, with strict destination containment and no symlinks.
            for member in members:
                relative=PurePosixPath(member.name)
                target=stage.joinpath(*relative.parts)
                if member.isdir():
                    target.mkdir(parents=True,exist_ok=True,mode=0o700)
                elif member.isfile():
                    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                    stream=tar.extractfile(member)
                    if stream is None:
                        raise ValueError("Archive member unreadable")
                    with stream, target.open("xb") as out:
                        shutil.copyfileobj(stream,out,1024*1024)
                    target.chmod(0o600)
            user=pwd.getpwnam("opentransfer")
            for subtree in ("var/lib/opentransfer/data","var/lib/opentransfer/files"):
                for directory,dirs,files in os.walk(stage/subtree):
                    os.chown(directory,user.pw_uid,user.pw_gid)
                    for name in files:
                        os.chown(os.path.join(directory,name),user.pw_uid,user.pw_gid)
            stamp=uuid.uuid4().hex[:12]
            previous=[]
            try:
                subprocess.run(["systemctl","stop","opentransfer.service"],check=True)
                for rel in TARGETS:
                    dest=Path("/")/rel
                    backup=dest.with_name(dest.name+".before-restore-"+stamp)
                    if backup.exists() or dest.is_symlink() or not dest.is_dir():
                        raise ValueError("Unexpected or unsafe destination: "+str(dest))
                    os.replace(dest,backup)
                    previous.append((dest,backup))
                    os.replace(stage/rel,dest)
                subprocess.run(["systemctl","start","opentransfer.service"],check=True)
                subprocess.run(["/usr/local/sbin/opentransfer-admin","doctor"],check=True)
                print("Restore verified and service started.")
                print("Previous directories preserved as *.before-restore-"+stamp)
                print("Remove them only after confirming application data and permissions.")
            except BaseException:
                subprocess.run(["systemctl","stop","opentransfer.service"],check=False)
                for dest,backup in reversed(previous):
                    if dest.exists():
                        shutil.rmtree(dest)
                    os.replace(backup,dest)
                subprocess.run(["systemctl","start","opentransfer.service"],check=False)
                raise

def main():
    parser=argparse.ArgumentParser(description="OpenTransfer native backup verifier/restorer")
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify",action="store_true",help="Validate archive without modifying data")
    mode.add_argument("--apply",action="store_true",help="Restore the archive")
    parser.add_argument("archive")
    parser.add_argument("--confirm-overwrite",action="store_true")
    args=parser.parse_args()
    try:
        restore(args.archive,args.apply,args.confirm_overwrite)
    except (ValueError,OSError,tarfile.TarError,subprocess.CalledProcessError) as error:
        print(f"OpenTransfer restore failed: {error}",file=sys.stderr)
        raise SystemExit(2)

if __name__=="__main__":
    main()
