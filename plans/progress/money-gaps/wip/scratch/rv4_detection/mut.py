"""Break checks on copies of head (3b28f73): each mutation applied to a fresh copy, the DN2 tests run, the copy removed."""
import os, shutil, subprocess, sys
R = "/tmp/claude-0/s/930212557688/scratchpad/rv4_detection"
HEAD = f"{R}/trees/head"
MUTS = {
    "A_sec_without_status1": ("remitwatch/archive_rules.py",
        """        sec = [x for x in ans if not _same_payer(x, a) and (x.status in SECONDARY_STATUSES
                                                            or (x.status in PRIMARY_STATUSES and _after_other_payer(x)))
               and x.standing > 0""",
        """        sec = [x for x in ans if not _same_payer(x, a) and (x.status in SECONDARY_STATUSES)
               and x.standing > 0"""),
    "B_primary_on_file_counts_share": ("remitwatch/archive_rules.py",
        """x.status in PRIMARY_STATUSES and not _after_other_payer(x)
               and (x.paid_on or "") <= first_sec""",
        """x.status in PRIMARY_STATUSES
               and (x.paid_on or "") <= first_sec"""),
    "C_k14_without_status1": ("remitwatch/detect.py",
        """(e[3] in ("2", "3", "20", "21")
                                                             or (e[3] in ("1", "19") and self._another_payers_share(e, denier)))]""",
        """(e[3] in ("2", "3", "20", "21"))]"""),
    "D_k14_by_payer_id_only": ("remitwatch/detect.py",
        """or (e[3] in ("1", "19") and self._another_payers_share(e, denier)))]""",
        """or (e[3] in ("1", "19") and self._after_other_payer(self._line_of(e[8]) or {"line_key": e[8]})))]"""),
    "E_helper_without_other_payer_test": ("remitwatch/detect.py",
        """return x is not None and self._who_answered(x) != denier and self._after_other_payer(x)""",
        """return x is not None and self._after_other_payer(x)"""),
    "F_helper_without_carc_test": ("remitwatch/detect.py",
        """return x is not None and self._who_answered(x) != denier and self._after_other_payer(x)""",
        """return x is not None and self._who_answered(x) != denier"""),
    "G_half_test_inclusive": ("remitwatch/detect.py",
        """return (e[2] or 0) < 0.5 * expected and self._another_payers_share(e, denier)""",
        """return (e[2] or 0) <= 0.5 * expected and self._another_payers_share(e, denier)"""),
    "H_k14_status_19_dropped": ("remitwatch/detect.py",
        """or (e[3] in ("1", "19") and self._another_payers_share(e, denier)))]""",
        """or (e[3] == "1" and self._another_payers_share(e, denier)))]"""),
    "I_sec_status_19_dropped": ("remitwatch/archive_rules.py",
        """or (x.status in PRIMARY_STATUSES and _after_other_payer(x)))""",
        """or (x.status == "1" and _after_other_payer(x)))"""),
}
SEL = ("supplement or denying_payers_own or another_payers_share_under_half or medicares_own_answer or share_alone_item "
       "or token_from_the_same_company or group_of_many_payers or another_payers_payment_as_primary")
env = {k: v for k, v in os.environ.items()
       if not k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "REMITWATCH_")) and k != "ANTHROPIC_BASE_URL"}
which = sys.argv[1:] or list(MUTS)
for name in which:
    path, old, new = MUTS[name]
    tree = f"{R}/trees/mut_{name}"
    if os.path.exists(tree):
        shutil.rmtree(tree)
    shutil.copytree(HEAD, tree, symlinks=True)
    p = os.path.join(tree, path)
    s = open(p).read()
    assert s.count(old) == 1, (name, s.count(old))
    open(p, "w").write(s.replace(old, new))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=failed",
                        "tests/test_detect_more_money_gaps.py", "-k", SEL], cwd=tree, env=env, capture_output=True, text=True)
    lines = r.stdout.splitlines()
    fails = [ln.split(" - ")[0].replace("FAILED tests/test_detect_more_money_gaps.py::", "") for ln in lines if ln.startswith("FAILED")]
    print(f"== {name}: {lines[-1] if lines else r.stderr[-300:]}")
    for f in fails:
        print("   ", f)
    sys.stdout.flush()
    shutil.rmtree(tree)
