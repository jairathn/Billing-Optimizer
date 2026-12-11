"""Break checks on copies of the final head's detect.py: each mutation is applied to a fresh copy of the head tree's
detect.py inside trees/mut, the named tests run, and the copy is put back and compared with cmp. Never touches the
worktree. Usage: python3 mut.py <name> (or 'all')."""
import filecmp
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HEAD = os.path.join(HERE, "trees", "head", "remitwatch", "detect.py")
MUT = os.path.join(HERE, "trees", "mut")
TARGET = os.path.join(MUT, "remitwatch", "detect.py")
SUPP_K = "supplement or denying_payers_own_answer"
WORKED_K = "test_a_rate_review_a_person_worked_still_carries_the_rest"

MUTATIONS = {
    # 684a1d1 (12b2cec here)
    "filter_off": ([("            own = [e for e in events if not self._second_payers_share(e, denier, expected)]\n",
                     "            own = list(events)\n")], SUPP_K),
    "no_exit_when_only_share": ([("            if not own:\n                return None\n            short = self._paid_short(l, own, mine, expected)",
                                  "            short = self._paid_short(l, own, mine, expected)")], SUPP_K),
    "no_half_test": ([("        if (e[2] or 0) >= 0.5 * expected:\n            return False\n        x = self._line_of(e[8])",
                       "        x = self._line_of(e[8])")], SUPP_K),
    "no_other_payer_test": ([("        return self._who_answered(x) != denier and self._after_other_payer(x)",
                              "        return self._after_other_payer(x)")], SUPP_K),
    "no_carc_test": ([("        return self._who_answered(x) != denier and self._after_other_payer(x)",
                       "        return self._who_answered(x) != denier")], SUPP_K + " or another_administrator or many_payers"),
    "group_only": ([("        return x.get(\"payer_group\"), (x.get(\"payer_name\") if x.get(\"payer_group\") in MANY_PAYER_GROUPS else None)",
                     "        return x.get(\"payer_group\"), None")], SUPP_K + " or many_payers or administrator"),
    "carc_line_only": ([("        return any(rc in AFTER_OTHER_CARCS and g != \"PR\" for g, rc, _a in self.adj.get(l[\"line_key\"], [])) \\\n"
                         "            or any(rc in AFTER_OTHER_CARCS and g != \"PR\" for g, rc, _a in self.claim_adj.get(l.get(\"claim_key\"), []))",
                         "        return any(rc in AFTER_OTHER_CARCS and g != \"PR\" for g, rc, _a in self.adj.get(l[\"line_key\"], []))")],
                       SUPP_K),
    # 674548f (6cb9f09)
    "no_pattern_lines": ([("        for worked in (self.pattern_lines, self.old_worked_lines):",
                           "        for worked in (self.old_worked_lines,):")], WORKED_K),
    "no_old_worked_lines": ([("        for worked in (self.pattern_lines, self.old_worked_lines):",
                              "        for worked in (self.pattern_lines,):")], WORKED_K),
}


def run(name: str) -> str:
    edits, k = MUTATIONS[name]
    src = open(HEAD).read()
    out = src
    for old, new in edits:
        assert out.count(old) == 1, (name, out.count(old), old[:80])
        out = out.replace(old, new)
    open(TARGET, "w").write(out)
    env = {k_: v for k_, v in os.environ.items()
           if not k_.startswith(("ANTHROPIC_BASE_URL", "SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "REMITWATCH_"))}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=failed",
                        "tests/test_detect_more_money_gaps.py", "-k", k], cwd=MUT, env=env, capture_output=True, text=True)
    shutil.copyfile(HEAD, TARGET)
    same = filecmp.cmp(HEAD, TARGET, shallow=False)
    last = [ln for ln in r.stdout.splitlines() if " passed" in ln or " failed" in ln][-1:]
    failed = sorted({ln.split("::")[1].split(" ")[0] for ln in r.stdout.splitlines() if ln.startswith("FAILED")})
    return f"{name}: {last} restored_equal={same}\n   " + "\n   ".join(failed)


if __name__ == "__main__":
    names = list(MUTATIONS) if sys.argv[1] == "all" else sys.argv[1:]
    for n in names:
        print(run(n), flush=True)
