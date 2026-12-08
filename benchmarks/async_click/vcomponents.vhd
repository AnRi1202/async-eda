-- Simulation binding for the identity LUT used by the upstream delay chain.
library ieee;
use ieee.std_logic_1164.all;
package vcomponents is
  component lut1 is
    generic (init : bit_vector := "10");
    port (I0 : in std_ulogic; O : out std_ulogic);
  end component;
end package;
