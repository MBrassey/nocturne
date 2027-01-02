"""For the tests that run the player's programs in Unicorn: system() puts Nocturne into memory. And watch() instead of hook_add().

Unicorn 2.1.4 loses its way when a hook watches a load or a store that stands in an IT block (instructions with a condition). What is left of
that condition stays behind, and at the beginning of the next piece of code one instruction is left out, without a word."""
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M4, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_XPSR

CONDITION = 0x0600fc00  # in xPSR: what is left of an IT block


def watch(u, kind, do, begin, end):
    """do(u, kind, address, bytes, value, 0) before each load (UC_HOOK_MEM_READ) or store (.._WRITE) from begin to end, that included"""
    def both(u, *what):
        do(u, *what)
        state = u.reg_read(UC_ARM_REG_XPSR)
        if state & CONDITION: u.reg_write(UC_ARM_REG_XPSR, state & ~CONDITION)
    u.hook_add(kind, both, begin=begin, end=end)


def system(u, folder, first):
    """All four parts of the system (os/ in folder) and what only its start needs, in their places: the very first lines of os/src/start.s
    run here, up to the first one that they have unpacked (__codec_start)"""
    for at, name in (0x120000, 'a02os.bin'), (0x300000, 'more.bin'), (0x200000, 'side.bin'):
        u.mem_write(at, (folder / name).read_bytes())
    u.emu_start(0x120001, first)


def test(watch=watch):
    """movs r3,#0; cmp r3,#0; ite ne; ldrne r1,[r0,#4]; ldreq r1,[r0]; cmp r3,#1; beq end; adds r4,#1; adds r5,#1; end: b end
    and the same with strne and streq. True: both additions are done, with a hook on r0's address, too"""
    for kind, access in (UC_HOOK_MEM_READ, '41680168'), (UC_HOOK_MEM_WRITE, '41600160'):
        code = bytes.fromhex('0023002b14bf' + access + '012b01d001340135fee7')
        u, seen = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS), []
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        u.mem_map(0x1000, 0x1000); u.mem_write(0x1000, code); u.mem_map(0x20000, 0x1000)
        u.reg_write(UC_ARM_REG_R0, 0x20000)
        watch(u, kind, lambda u, k, at, *_: seen.append(at), 0x20000, 0x20fff)
        u.emu_start(0x1001, 0x1000 + len(code) - 2)
        if (seen, u.reg_read(UC_ARM_REG_R4), u.reg_read(UC_ARM_REG_R5)) != ([0x20000], 1, 1): return False
    return True


assert test(), 'the emulator leaves out instructions: see watch()'
