"""IOS-XE style CLI for the simulator.

* `run_show()`   – read-only commands (used by the DNAC Command Runner emulation)
* `run_exec()`   – exec commands over the emulated lab SSH channel
* `apply_config()` – configuration mode over the emulated lab SSH channel

Output formats follow real IOS-XE closely so the same parsers work against
a real lab switch.
"""
from __future__ import annotations

import re

from ..netutil import canonical_iface, short_iface
from .model import COPP_POLICY, DEFINED_POLICIES, SHAPE_POLICY, BULK_CAP_PCT, Device, Iface, Network

READ_ONLY_PREFIXES = ("show ",)

INVALID = "% Invalid input detected at '^' marker."


def _norm(cmd: str) -> str:
    return re.sub(r"\s+", " ", cmd.strip())


def _iface_arg(dev: Device, raw: str) -> Iface | None:
    name = canonical_iface(raw)
    return dev.ifaces.get(name) if name else None


# ── running-config ───────────────────────────────────────────────────────
def render_running_config(dev: Device) -> str:
    out = [
        "Building configuration...", "", "Current configuration : 4096 bytes", "!",
        f"! Last configuration change by netadmin", "version 17.12", "!",
        f"hostname {dev.name}", "!",
        "class-map match-any INTELLINET-BULK",
        " match dscp cs1",
        "!",
        f"policy-map {SHAPE_POLICY}",
        " class INTELLINET-BULK",
        f"  police cir percent {int(BULK_CAP_PCT * 100)}",
        "   conform-action transmit",
        "   exceed-action drop",
        " class class-default",
        "!",
        f"policy-map {COPP_POLICY}",
        " class class-default",
        "  police rate 1000 pps",
        "!",
        "spanning-tree mode rapid-pvst",
        "spanning-tree portfast bpduguard default",
        "!",
    ]
    for i in dev.ifaces.values():
        out += render_interface_config(i)
    out += ["interface Vlan1", f" ip address {dev.ip} 255.255.255.0", "!", "control-plane"]
    if dev.copp_input:
        out.append(f" service-policy input {dev.copp_input}")
    out += ["!", "end"]
    return "\n".join(out)


def render_interface_config(i: Iface) -> list[str]:
    lines = [f"interface {i.name}"]
    if i.description:
        lines.append(f" description {i.description}")
    if i.port_mode == "trunk":
        lines.append(" switchport mode trunk")
    else:
        lines += [" switchport access vlan 10", " switchport mode access", " spanning-tree portfast"]
    if i.speed_cfg != "auto":
        lines.append(f" speed {i.speed_cfg}")
    if i.duplex_cfg != "auto":
        lines.append(f" duplex {i.duplex_cfg}")
    if i.policy_out:
        lines.append(f" service-policy output {i.policy_out}")
    if i.shutdown:
        lines.append(" shutdown")
    lines.append("!")
    return lines


def parse_running_config(text: str) -> dict:
    """Parse the subset of config the simulator owns (for configure replace)."""
    state: dict = {"interfaces": {}, "copp_input": None}
    ctx = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.startswith("!"):
            ctx = None if line.startswith("!") else ctx
            continue
        if line.startswith("interface "):
            name = canonical_iface(line.split(None, 1)[1])
            ctx = ("if", name)
            if name:
                state["interfaces"][name] = {"shutdown": False, "speed": "auto", "duplex": "auto",
                                             "policy_out": None, "description": ""}
            continue
        if line.startswith("control-plane"):
            ctx = ("cp", None)
            continue
        if not line.startswith(" "):
            ctx = None
            continue
        body = line.strip()
        if ctx and ctx[0] == "if" and ctx[1]:
            cfg = state["interfaces"][ctx[1]]
            if body == "shutdown":
                cfg["shutdown"] = True
            elif body.startswith("speed "):
                cfg["speed"] = body.split()[1]
            elif body.startswith("duplex "):
                cfg["duplex"] = body.split()[1]
            elif body.startswith("service-policy output "):
                cfg["policy_out"] = body.split()[2]
            elif body.startswith("description "):
                cfg["description"] = body.split(None, 1)[1]
        elif ctx and ctx[0] == "cp" and body.startswith("service-policy input "):
            state["copp_input"] = body.split()[2]
    return state


# ── show commands ────────────────────────────────────────────────────────
def run_show(net: Network, dev: Device, command: str) -> tuple[bool, str]:
    cmd = _norm(command)
    low = cmd.lower()
    now = net.clock()
    if not low.startswith("show "):
        return False, INVALID
    if low == "show version":
        return True, (f"Cisco IOS XE Software, Version {dev.os_version}\n"
                      f"{dev.name} uptime is 3 weeks, 2 days, 4 hours, 11 minutes\n"
                      f"cisco {dev.platform} processor with 1868879K bytes of memory.\n"
                      f"Processor board ID {dev.serial}")
    if low in ("show processes cpu sorted", "show processes cpu"):
        return True, _show_cpu(dev, now)
    if low in ("show interfaces status",):
        return True, _show_int_status(dev)
    if low == "show interfaces status err-disabled":
        return True, _show_errdisabled(dev)
    if low == "show interfaces counters errors":
        return True, _show_counter_errors(dev)
    if low == "show interfaces":
        return True, "\n".join(_show_interface(dev, i) for i in dev.ifaces.values())
    if low.startswith("show interfaces "):
        i = _iface_arg(dev, cmd.split(None, 2)[2])
        if not i:
            return False, INVALID
        return True, _show_interface(dev, i)
    if low == "show ip interface brief":
        return True, _show_ip_brief(dev)
    if low == "show logging":
        lines = [m for _, m in dev.logs[-40:]]
        return True, ("Syslog logging: enabled (0 messages dropped, 0 flushes)\n"
                      "    Buffer logging:  level debugging\n\nLog Buffer (102400 bytes):\n" + "\n".join(lines))
    if low == "show debugging":
        if not dev.debugs:
            return True, ""
        return True, "IP:\n" + "\n".join(f"  IP packet debugging is on (detailed)" for _ in dev.debugs)
    if low.startswith("show policy-map interface "):
        i = _iface_arg(dev, cmd.split(None, 3)[3])
        if not i:
            return False, INVALID
        return True, _show_policy_iface(i)
    if low == "show policy-map control-plane":
        if not dev.copp_input:
            return True, ""
        return True, (f" Control Plane\n\n  Service-policy input: {dev.copp_input}\n\n"
                      f"    Class-map: class-default (match-any)\n      police:\n          rate 1000 pps\n")
    if low == "show running-config":
        return True, render_running_config(dev)
    if low.startswith("show running-config interface "):
        i = _iface_arg(dev, cmd.split(None, 3)[3])
        if not i:
            return False, INVALID
        return True, "Building configuration...\n\n" + "\n".join(render_interface_config(i)) + "\nend"
    if low in ("show cdp neighbors", "show cdp neighbor"):
        return True, _show_cdp(net, dev)
    return False, INVALID


def _show_cpu(dev: Device, now: float) -> str:
    cpu = dev.cpu_pct(now)
    irq = 3 if not dev.cp_flood_pps else 11
    lines = [f"CPU utilization for five seconds: {int(cpu)}%/{irq}%; one minute: {int(cpu)}%; "
             f"five minutes: {int(max(cpu - 6, dev.cpu_base))}%",
             " PID Runtime(ms)     Invoked      uSecs   5Sec   1Min   5Min TTY Process"]
    for pid, (name, pct) in enumerate(dev.processes(now), start=80):
        lines.append(f"{pid:4d} {int(pct * 91234):11d} {int(pct * 4321 + 17):11d} {int(pct * 9 + 3):10d} "
                     f"{pct:5.2f}% {pct:5.2f}% {max(pct - 1, 0):5.2f}%   0 {name}")
    return "\n".join(lines)


def _status_word(i: Iface) -> tuple[str, str]:
    if i.shutdown:
        return "administratively down", "down"
    if i.oper_up:
        return "up", "up"
    return "down", "down"


def _show_interface(dev: Device, i: Iface) -> str:
    st, proto = _status_word(i)
    c = {k: int(v) for k, v in i.counters.items()}
    r = i.rates()
    duplex = "Full-duplex" if i.duplex == "full" else "Half-duplex"
    speed = f"{i.speed}Mb/s"
    if not i.oper_up:
        duplex, speed = "Auto-duplex", "Auto-speed"
        if i.duplex_cfg != "auto":
            duplex = f"{i.duplex_cfg.capitalize()}-duplex"
        if i.speed_cfg != "auto":
            speed = f"{i.speed_cfg}Mb/s"
    txload = max(1, int(255 * r["util_pct"] / 100)) if i.oper_up else 1
    lines = [
        f"{i.name} is {st}, line protocol is {proto} ({i.status_reason})",
        f"  Hardware is Gigabit Ethernet, address is {i.mac} (bia {i.mac})",
    ]
    if i.description:
        lines.append(f"  Description: {i.description}")
    lines += [
        f"  MTU 1500 bytes, BW {i.speed * 1000} Kbit/sec, DLY 10 usec,",
        f"     reliability 255/255, txload {txload}/255, rxload 1/255",
        "  Encapsulation ARPA, loopback not set",
        "  Keepalive set (10 sec)",
        f"  {duplex}, {speed}, media type is 10/100/1000BaseTX",
        "  input flow-control is on, output flow-control is unsupported",
        "  Last clearing of \"show interface\" counters never",
        f"  Input queue: 0/2000/0/0 (size/max/drops/flushes); Total output drops: {c['out_drops']}",
        f"  Queueing strategy: fifo",
        "  Output queue: 0/40 (size/max)",
        f"  30 second input rate {int(r['in_mbps'] * 1e6)} bits/sec, {int(r['in_pkts'] + r['in_errors'])} packets/sec",
        f"  30 second output rate {int(r['out_mbps'] * 1e6)} bits/sec, {int(r['out_pkts'])} packets/sec",
        f"     {c['in_pkts']} packets input, {c['in_bytes']} bytes, 0 no buffer",
        f"     Received {c['in_pkts'] // 50} broadcasts ({c['in_pkts'] // 80} multicasts)",
        f"     {c['runts']} runts, 0 giants, 0 throttles",
        f"     {c['in_errors']} input errors, {c['crc']} CRC, 0 frame, 0 overrun, 0 ignored",
        "     0 watchdog, 0 multicast, 0 pause input",
        "     0 input packets with dribble condition detected",
        f"     {c['out_pkts']} packets output, {c['out_bytes']} bytes, 0 underruns",
        f"     {c['out_errors']} output errors, {c['late_collisions']} collisions, {c['resets']} interface resets",
        "     0 unknown protocol drops",
        f"     0 babbles, {c['late_collisions']} late collision, 0 deferred",
        "     0 lost carrier, 0 no carrier, 0 pause output",
        "     0 output buffer failures, 0 output buffers swapped out",
    ]
    return "\n".join(lines)


def _show_int_status(dev: Device) -> str:
    lines = ["Port         Name               Status       Vlan       Duplex  Speed Type"]
    for i in dev.ifaces.values():
        status = i.status_reason
        vlan = "trunk" if i.port_mode == "trunk" else "10"
        if i.oper_up:
            duplex = ("a-" if i.duplex_cfg == "auto" else "") + i.duplex
            speed = ("a-" if i.speed_cfg == "auto" else "") + str(i.speed)
        else:
            duplex = i.duplex_cfg
            speed = i.speed_cfg
        lines.append(f"{short_iface(i.name):<12} {i.description[:18]:<18} {status:<12} {vlan:<10} "
                     f"{duplex:>6} {speed:>6} 10/100/1000BaseTX")
    return "\n".join(lines)


def _show_errdisabled(dev: Device) -> str:
    lines = ["Port         Name               Status       Reason               Err-disabled Vlans"]
    for i in dev.ifaces.values():
        if i.err_disabled:
            lines.append(f"{short_iface(i.name):<12} {i.description[:18]:<18} err-disabled {i.err_disabled:<20}")
    return "\n".join(lines)


def _show_counter_errors(dev: Device) -> str:
    lines = ["", "Port        Align-Err     FCS-Err    Xmit-Err     Rcv-Err  UnderSize  OutDiscards"]
    for i in dev.ifaces.values():
        c = {k: int(v) for k, v in i.counters.items()}
        lines.append(f"{short_iface(i.name):<11} {0:>10} {c['crc']:>11} {c['out_errors']:>11} "
                     f"{c['in_errors']:>11} {c['runts']:>10} {c['out_drops']:>12}")
    return "\n".join(lines)


def _show_ip_brief(dev: Device) -> str:
    lines = ["Interface              IP-Address      OK? Method Status                Protocol",
             f"{'Vlan1':<22} {dev.ip:<15} YES NVRAM  {'up':<21} up"]
    for i in dev.ifaces.values():
        st, proto = _status_word(i)
        lines.append(f"{i.name:<22} {'unassigned':<15} YES unset  {st:<21} {proto}")
    return "\n".join(lines)


def _show_policy_iface(i: Iface) -> str:
    if not i.policy_out:
        return ""
    drops = int(i.counters["policy_drops"])
    return (f" {i.name}\n\n  Service-policy output: {i.policy_out}\n\n"
            f"    Class-map: INTELLINET-BULK (match-any)\n      Match: dscp cs1 (8)\n      police:\n"
            f"          cir {int(BULK_CAP_PCT * 100)} %\n"
            f"        exceeded {drops} packets; actions:\n          drop\n\n"
            f"    Class-map: class-default (match-any)\n      Match: any\n")


def _show_cdp(net: Network, dev: Device) -> str:
    lines = ["Capability Codes: R - Router, S - Switch, I - IGMP", "",
             "Device ID        Local Intrfce     Holdtme    Capability  Platform  Port ID"]
    for i in dev.ifaces.values():
        if i.neighbor_device and i.neighbor_port and i.oper_up:
            peer = net.devices[i.neighbor_device]
            lines.append(f"{peer.name:<16} {short_iface(i.name):<17} 150        R S I      "
                         f"{peer.platform[:9]:<9} {short_iface(i.neighbor_port)}")
    return "\n".join(lines)


# ── exec commands (lab SSH channel) ──────────────────────────────────────
def run_exec(net: Network, dev: Device, command: str) -> tuple[bool, str]:
    cmd = _norm(command)
    low = cmd.lower()
    if low.startswith("show "):
        return run_show(net, dev, cmd)
    if low in ("undebug all", "no debug all", "u all"):
        dev.debugs.clear()
        return True, "All possible debugging has been turned off"
    if low.startswith("debug ") or low.startswith("terminal "):
        return False, "% Command not permitted by Intelli-Net lab policy"
    m = re.fullmatch(r"copy running-config flash:([A-Za-z0-9_.\-]+)", cmd)
    if m:
        dev.flash[m.group(1)] = render_running_config(dev)
        return True, f"Destination filename [{m.group(1)}]? \n{len(dev.flash[m.group(1)])} bytes copied"
    m = re.fullmatch(r"configure replace flash:([A-Za-z0-9_.\-]+)( force)?", cmd)
    if m:
        text = dev.flash.get(m.group(1))
        if text is None:
            return False, f"%Error opening flash:{m.group(1)} (No such file or directory)"
        _replace_config(net, dev, text)
        return True, "Rollback Done"
    if low in ("write memory", "wr", "copy running-config startup-config"):
        return True, "Building configuration...\n[OK]"
    return False, INVALID


def _replace_config(net: Network, dev: Device, text: str) -> None:
    now = net.clock()
    state = parse_running_config(text)
    for name, cfg in state["interfaces"].items():
        i = dev.ifaces.get(name)
        if not i:
            continue
        changed = (i.shutdown, i.speed_cfg, i.duplex_cfg) != (cfg["shutdown"], cfg["speed"], cfg["duplex"])
        i.shutdown, i.speed_cfg, i.duplex_cfg = cfg["shutdown"], cfg["speed"], cfg["duplex"]
        i.policy_out = cfg["policy_out"]
        if changed:
            i.last_change = now
            i.counters["resets"] += 1
    dev.copp_input = state["copp_input"]
    dev.log(now, "%SYS-5-CONFIG_R: Config Replace is Done")
    net.sync_links()


def apply_config(net: Network, dev: Device, lines: list[str]) -> tuple[bool, str]:
    """Configuration mode. Stops at the first invalid line (like Netmiko + error pattern)."""
    now = net.clock()
    out = [f"{dev.name}(config)#"]
    ctx: tuple[str, Iface | None] | None = None
    for raw in lines:
        line = _norm(raw)
        low = line.lower()
        if not line or line == "!":
            continue
        out.append(line)
        if low in ("end", "exit"):
            ctx = None
            continue
        if low.startswith("interface "):
            i = _iface_arg(dev, line.split(None, 1)[1])
            if not i:
                out.append(INVALID)
                return False, "\n".join(out)
            ctx = ("if", i)
            continue
        if low == "control-plane":
            ctx = ("cp", None)
            continue
        if ctx and ctx[0] == "if" and ctx[1] is not None:
            i = ctx[1]
            ok = _apply_iface_line(net, dev, i, low, line, now)
        elif ctx and ctx[0] == "cp":
            ok = _apply_cp_line(dev, low, line)
        else:
            ok = False
        if not ok:
            out.append(INVALID)
            return False, "\n".join(out)
    dev.log(now, "%SYS-5-CONFIG_I: Configured from console by intellinet on vty0 (10.10.20.10)")
    net.sync_links()
    return True, "\n".join(out)


def _apply_iface_line(net: Network, dev: Device, i: Iface, low: str, line: str, now: float) -> bool:
    if low == "shutdown":
        if not i.shutdown:
            i.shutdown, i.last_change = True, now
            i.err_disabled = None
            dev.log(now, f"%LINK-5-CHANGED: Interface {i.name}, changed state to administratively down")
        return True
    if low == "no shutdown":
        if i.shutdown:
            i.shutdown, i.last_change = False, now
            if i.oper_up:
                dev.log(now, f"%LINK-3-UPDOWN: Interface {i.name}, changed state to up")
                dev.log(now, f"%LINEPROTO-5-UPDOWN: Line protocol on Interface {i.name}, changed state to up")
            if i.errdisable_persistent:
                i.rearm_at = now + 3.0   # the loop is still there: BPDU guard fires again
        return True
    m = re.fullmatch(r"speed (auto|10|100|1000)", low)
    if m or low == "no speed":
        new = m.group(1) if m else "auto"
        if new != i.speed_cfg:
            i.speed_cfg, i.last_change = new, now
            i.counters["resets"] += 1
        return True
    m = re.fullmatch(r"duplex (auto|full|half)", low)
    if m or low == "no duplex":
        new = m.group(1) if m else "auto"
        if new != i.duplex_cfg:
            i.duplex_cfg, i.last_change = new, now
            i.counters["resets"] += 1
        return True
    m = re.fullmatch(r"(no )?service-policy output (\S+)", line, flags=re.I)
    if m:
        name = m.group(2)
        if name not in DEFINED_POLICIES:
            return False
        i.policy_out = None if m.group(1) else name
        return True
    if low.startswith("description "):
        i.description = line.split(None, 1)[1][:60]
        return True
    return False


def _apply_cp_line(dev: Device, low: str, line: str) -> bool:
    m = re.fullmatch(r"(no )?service-policy input (\S+)", line, flags=re.I)
    if not m or m.group(2) not in DEFINED_POLICIES:
        return False
    dev.copp_input = None if m.group(1) else m.group(2)
    return True
