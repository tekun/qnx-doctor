"""Every rule has at least one positive (must fire) and one negative (must stay quiet) case."""

import pytest

from qnx_doctor.lint import fix_text, lint_text
from qnx_doctor.rules import RULES

C = "x.c"
MK = "Makefile"

POSITIVE = {
    "QD101": (C, "void f(void){ id = InterruptAttach(4, isr, NULL, 0, 0); }"),
    "QD102": (C, "void f(void){ SIGEV_INTR_INIT(&ev); }"),
    "QD103": (C, "void f(void){ pthread_sleepon_lock(); }"),
    "QD104": (C, "void f(void){ napms(10); }"),
    "QD105": (C, "void f(char*b){ itoa(5, b, 10); }"),
    "QD106": (C, "void f(void){ void *p = _smalloc(10); }"),
    "QD107": (C, "void f(void){ ThreadCreate(0, fn, 0, 0); }"),
    "QD108": (C, "void f(void){ SyncMutexEvent(&m, &ev); }"),
    "QD109": (C, "void f(void){ MsgKeyData(r, 0, 0, 0, 0, 0); }"),
    "QD110": (C, "void f(void){ MsgPause(r, 0); }"),
    "QD111": (C, "int a = PROCMGR_AID_INTERRUPTEVENT;"),
    "QD112": (C, "void f(void){ posix_spawnattr_setrunmask(&a, 1); }"),
    "QD113": (C, "int h(void){ return _RESMGR_ERRNO(EINVAL); }"),
    "QD114": (C, "void f(void){ sigblock(1); }"),
    "QD115": (C, 'void f(void){ int fd = open("/dev/mem", O_RDWR); }'),
    "QD116": (C, "void f(void){ ClockPeriod(CLOCK_REALTIME, &newp, NULL, 0); }"),
    "QD117": (C, "void f(void){ ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, _NTO_COF_UNREGEVENTS); }"),
    "QD118": (C, "void f(void){ int rcvid; }"),
    "QD119": (C, "void f(void){ x = SYSPAGE_ENTRY(qtime)->nsec; }"),
    "QD120": (C, "void f(void){ pthread_rwlockattr_setclock(&a, CLOCK_MONOTONIC); }"),
    "QD121": (C, "void f(void){ ThreadCtl(_NTO_TCTL_IO, 0); }"),
    "QD122": (C, "void f(void){ p = mmap(0, 4096, PROT_READ, MAP_SHARED, fd, 0); pthread_mutex_init(&p->m, NULL); }"),
    "QD123": (C, "void f(void){ inotify_init(); }"),
    "QD124": (MK, "CXXFLAGS += -std=c++14\n"),
    "QD125": (MK, "LDLIBS = -lmq\n"),
    "QD126": (MK, "CC = qcc -Vgcc_ntoarmv7le\n"),
    "QD127": (C, "void f(void){ SIGEV_PULSE_INIT(&m.ev, c, 10, 1, 0); MsgSend(coid, &m, sizeof m, 0, 0); }"),
    "QD128": (MK.replace("Makefile", "x.build"), "PATH=/proc/boot procnto-smp-instr -v -U\n"),
    "QD201": (C, "void s(void){ for(;;){ rcvid = MsgReceive(chid, &m, sizeof m, NULL); if (rcvid == 0) continue; if (rcvid == -1) break; } }"),
    "QD202": (C, "void s(void){ rcvid_t rcvid = MsgReceive(chid, &m, sizeof m, NULL); if (rcvid == -1) return; MsgReply(rcvid, 0, 0, 0); }"),
    "QD203": (C, "void s(void){ rcvid_t rcvid = MsgReceive(chid, &m, sizeof m, NULL); if (rcvid == 0) return; MsgReply(rcvid, 0, 0, 0); }"),
    "QD204": (C, "void f(void){ coid = ConnectAttach(0, 0, chid, 0, 0); }"),
    "QD205": (C, "void s(void){ a = name_attach(NULL, \"x\", 0); rcvid = MsgReceive(a->chid, &m, sizeof m, NULL); MsgReply(rcvid,0,0,0); }"),
    "QD206": (C, "void s(void){ a = name_attach(NULL, \"x\", 0); rcvid = MsgReceive(a->chid, &m, sizeof m, NULL); MsgReply(rcvid,0,0,0); }"),
    "QD207": (C, "void c(void){ coid = name_open(\"x\", 0); }"),
    "QD208": (C, "void s(void){ MsgReply(0, EOK, NULL, 0); }"),
    "QD209": (C, "void s(void){ for(;;){ r = MsgReceive(ch, &m, 8, 0); MsgSend(other, &m, 8, 0, 0); MsgReply(r,0,0,0);} }"),
    "QD301": (C, "void *ist(void *a){ int id = InterruptAttachThread(4, 0); for(;;){ InterruptWait(0, NULL); } }"),
    "QD302": (C, "void *ist(void *a){ for(;;){ InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL); printf(\"x\"); } }"),
    "QD303": (C, "void f(void){ v = in8(port); }"),
    "QD304": (C, "void f(void){ r = mmap_device_memory(0, 4096, PROT_READ|PROT_WRITE, 0, 0xfe000000); }"),
    "QD305": (C, "void f(void){ InterruptDisable(); }"),
    "QD401": (C, "static int rd(resmgr_context_t *c, io_read_t *m, RESMGR_OCB_T *o){ return EOK; }\n"
                 "void i(void){ io_funcs.read = rd; }"),
    "QD402": (C, "static int wr(resmgr_context_t *c, io_write_t *m, RESMGR_OCB_T *o){ return EOK; }\n"
                 "void i(void){ io_funcs.write = wr; }"),
    "QD403": (C, "static int rd(resmgr_context_t *c, io_read_t *m, RESMGR_OCB_T *o){ "
                 "iofunc_read_verify(c,m,o,0); MsgReply(c->rcvid, 1, b, 1); return EOK; }\n"
                 "void i(void){ io_funcs.read = rd; }"),
    "QD404": (C, "void m(void){ resmgr_attach(d, &ra, \"/dev/x\", _FTYPE_ANY, 0, &cf, &iof, &at); }"),
    "QD501": (C, "void f(void){ pthread_attr_setschedpolicy(&a, SCHED_FIFO); }"),
    "QD502": (C, "void f(void){ sp.sched_priority = 255; }"),
}

NEGATIVE = {
    "QD101": (C, "void f(void){ id = InterruptAttachThread(4, 0); id2 = InterruptAttachEvent(4, &ev, 0); }"),
    "QD104": (C, "/* napms(10) in a comment */ void f(void){ const char *s = \"napms(1)\"; delay(10); }"),
    "QD118": (C, "void f(void){ rcvid_t rcvid; int count; }"),
    "QD121": (C, "void f(void){ ThreadCtl(_NTO_TCTL_IO_LEVEL, (void*)_NTO_IO_LEVEL_1); }"),
    "QD122": (C, "void f(void){ p = mmap(0, 4096, PROT_READ, MAP_SHARED, fd, 0); "
                 "pthread_mutexattr_setpshared(&a, PTHREAD_PROCESS_SHARED); pthread_mutex_init(&p->m, &a); }"),
    "QD126": (MK, "CC = qcc -Vgcc_ntox86_64\nCXX = q++ -Vgcc_ntoaarch64le_cxx\n"),
    "QD127": (C, "void f(void){ SIGEV_PULSE_INIT(&m.ev, c, 10, 1, 0); MsgRegisterEvent(&m.ev, coid); MsgSend(coid, &m, 8, 0, 0); }"),
    "QD201": (C, "void s(void){ rcvid = MsgReceive(chid, &m, sizeof m, NULL); MsgError(rcvid, ENOSYS); }"),
    "QD202": (C, "void s(void){ rcvid_t r = MsgReceive(c, &m, 8, 0); if (r == -1) return; if (r == 0) return; MsgReply(r,0,0,0);}"),
    "QD204": (C, "void f(void){ coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0); }"),
    "QD301": (C, "void *ist(void *a){ InterruptAttachThread(4, 0); for(;;){ InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL); } }"),
    "QD302": (C, "void *ist(void *a){ for(;;){ InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL); MsgSendPulse(c, 10, 1, 0); } }"),
    "QD303": (C, "void f(void){ ThreadCtl(_NTO_TCTL_IO_LEVEL, (void*)1); v = in8(port); }"),
    "QD304": (C, "void f(void){ r = mmap_device_memory(0, 4096, PROT_READ|PROT_WRITE|PROT_NOCACHE, 0, 0xfe000000); }"),
    "QD403": (C, "static int rd(resmgr_context_t *c, io_read_t *m, RESMGR_OCB_T *o){ "
                 "MsgReply(c->rcvid, 1, b, 1); return _RESMGR_NOREPLY; }\nvoid i(void){ io_funcs.read = rd; }"),
    "QD501": (C, "void f(void){ pthread_attr_setinheritsched(&a, PTHREAD_EXPLICIT_SCHED); "
                 "pthread_attr_setschedpolicy(&a, SCHED_FIFO); }"),
}


def ids(path, code, rule=None):
    return {f.rule for f in lint_text(code, path, select={rule} if rule else None)}


def test_every_rule_has_a_positive_case():
    assert {r.id for r in RULES} == set(POSITIVE)


@pytest.mark.parametrize("rule_id", sorted(POSITIVE))
def test_rule_fires(rule_id):
    path, code = POSITIVE[rule_id]
    assert rule_id in ids(path, code, rule_id)


@pytest.mark.parametrize("rule_id", sorted(NEGATIVE))
def test_rule_quiet(rule_id):
    path, code = NEGATIVE[rule_id]
    assert rule_id not in ids(path, code, rule_id)


def test_rule_metadata_complete():
    for r in RULES:
        assert r.severity in ("error", "warning", "note")
        assert r.docs and all(d.startswith("https://www.qnx.com/developers/docs/") for d in r.docs)
        assert r.fix and r.message


def test_suppression_comment():
    code = "void f(void){\n  napms(1); // qnx-doctor: ignore[QD104]\n  napms(2);\n}"
    found = [f.line for f in lint_text(code, C) if f.rule == "QD104"]
    assert found == [3]


def test_autofix_rcvid_and_napms_and_tctl():
    code = ("void f(void){\n  int rcvid;\n  napms(5);\n  ThreadCtl(_NTO_TCTL_IO, 0);\n"
            "  /* napms(9) stays in comment */\n}\n")
    new, applied = fix_text(code, C)
    assert "rcvid_t rcvid;" in new
    assert "delay(5);" in new
    assert "_NTO_TCTL_IO_LEVEL" in new
    assert "napms(9)" in new  # comments are not rewritten
    assert {"QD104", "QD118", "QD121"} <= set(applied)
    assert not {f.rule for f in lint_text(new, C)} & {"QD104", "QD118", "QD121"}


def test_autofix_build_file():
    new, applied = fix_text("CXXFLAGS = -std=gnu++14\nLDLIBS = -lsocket -lmq\n", MK)
    assert "-std=gnu++17" in new and "-lmq" not in new and "-lsocket" in new
    assert set(applied) == {"QD124", "QD125"}


def test_extern_c_and_namespace_functions_are_found():
    code = ('extern "C" {\nstatic int rd(resmgr_context_t *c, io_read_t *m, RESMGR_OCB_T *o){ return EOK; }\n}\n'
            "namespace drv {\nvoid i(){ io_funcs.read = rd; }\n}\n")
    assert "QD401" in ids("x.cpp", code)
