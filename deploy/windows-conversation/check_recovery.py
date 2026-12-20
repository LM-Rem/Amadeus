"""Extend the .101 package self-check with audio-free role and F1 recovery."""
import subprocess
import sys

import check_conversation as core
import check_voice


def main():
    core.PROBES = (
        *core.PROBES,
        ("probe_avatar_recovery", "no late result after recording/private/close"),
        ("probe_voice_recovery", "failed device uses only undrained blocks"),
    )
    result = check_voice.main()
    print("通过：角色可原位重试；固定声只重试未确认的日语语句块。")
    return result


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as err:
        print("检查未通过：" + str(err), file=sys.stderr)
        raise SystemExit(2)
