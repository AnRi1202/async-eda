# Power-only session. Full routed timing checks use the original 6_final.sdc.
read_liberty $::env(LIB)
read_db $::env(RESULTS)/6_final.odb
read_sdc $::env(RESULTS)/6_final.sdc
read_spef $::env(RESULTS)/6_final.spef
read_vcd -scope tb_gcd_transaction/dut $::env(ACTIVITY)
report_activity_annotation > $::env(OUT)/activity_coverage.txt
report_power -digits 8 -format json > $::env(OUT)/power.json
