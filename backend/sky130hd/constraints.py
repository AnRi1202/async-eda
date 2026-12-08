"""SDC for adjacent click stages and autonomous feedback."""


def write_sdc(path, depth, edges, budgets, margin, *, autonomous=False):
    lines = [f"create_clock -name ck{i} -period 10 [get_pins u_click_{i}.u_fire/X]"
             for i in range(depth)]
    lines.append("set_propagated_clock [all_clocks]")
    for (i, j, pin), budget in zip(edges, budgets):
        lines.append(f"set_max_delay {budget:.4f} -from [get_clocks ck{i}] -to [get_clocks ck{j}]")
        lines.append(f"set_min_delay {budget * (1 + margin):.4f} "
                     f"-from [get_pins u_click_{i}.g.u_phase/CLK] -to [get_pins u_click_{j}.u_fire/{pin}]")
    if autonomous:
        lines.append(f"set_max_delay {budgets[-1]:.4f} -from [get_clocks ck1] "
                     "-to [get_pins u_click_0.u_fire/B]")
    path.write_text("\n".join(lines) + "\n")
