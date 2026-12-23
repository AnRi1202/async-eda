# Average power of one VCD window (LIB, ODB, SDC, SPEF, VCD, OUT).
foreach lib $::env(LIB) { read_liberty $lib }
read_db $::env(ODB)
read_sdc $::env(SDC)
read_spef $::env(SPEF)
read_vcd -scope tb/dut $::env(VCD)
report_activity_annotation
report_power -digits 8 -format json > $::env(OUT)/power.json
