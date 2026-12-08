library ieee;
use ieee.std_logic_1164.all;
entity lut1 is
  generic (init : bit_vector := "10");
  port (I0 : in std_ulogic; O : out std_ulogic);
end entity;
architecture identity of lut1 is
begin
  assert init = "10" report "only the delay chain identity LUT is supported" severity failure;
  O <= I0;
end architecture;
