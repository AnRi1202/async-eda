-- Drive the external GCD and Fibonacci through their published top-level ports.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;

entity reference_tb is
  generic (seed : positive := 7; fib_count : positive := 128);
end entity;
architecture test of reference_tb is
  signal rst : std_logic := '1';
  signal start, f_ack, g_req, g_ack_out : std_logic := '0';
  signal f_req, g_ack_in, g_req_out : std_logic;
  signal ab : std_logic_vector(15 downto 0) := (others => '0');
  signal f_result, g_result : std_logic_vector(15 downto 0);
  signal gcd_done, fib_done : boolean := false;
begin
  gcd: entity work.GCD port map (AB=>ab, RESULT=>g_result, rst=>rst,
    i_req=>g_req, i_ack=>g_ack_in, o_req=>g_req_out, o_ack=>g_ack_out);
  fib: entity work.Fib port map (RESULT=>f_result, ack=>f_ack, req=>f_req, rst=>rst, start=>start);
  rst <= '0' after 100 ns;
  start <= '1' after 200 ns;

  process
    file inputs : text open read_mode is "operands.txt";
    file outputs : text open write_mode is "reference_gcd.txt";
    variable row_in, row_out : line;
    variable word, idx : natural := 0;
    variable value : std_logic_vector(15 downto 0);
    variable phase : std_logic;
  begin
    wait for 200 ns;
    while not endfile(inputs) loop
      readline(inputs, row_in); read(row_in, word);
      ab <= std_logic_vector(to_unsigned(word,16));
      wait for 20 ns;
      g_req <= not g_req;
      wait until g_ack_in = g_req;
      if g_req_out = g_ack_out then wait until g_req_out /= g_ack_out; end if;
      wait for 5 ns;
      value := g_result; phase := g_req_out;
      assert not is_x(value) and value(15 downto 8) = value(7 downto 0)
        report "GCD returned unequal or unknown halves" severity failure;
      wait for (5 + ((idx * seed) mod 87)) * 1 ns;
      assert phase = g_req_out and value = g_result report "GCD lost pending result" severity failure;
      write(row_out, to_integer(unsigned(value(7 downto 0)))); writeline(outputs, row_out);
      g_ack_out <= phase; wait for 30 ns;
      assert g_ack_in = g_req and g_req_out = g_ack_out report "unexpected GCD transaction" severity failure;
      idx := idx + 1;
    end loop;
    gcd_done <= true; wait;
  end process;

  process
    file outputs : text open write_mode is "reference_fib.txt";
    variable row_out : line;
    variable value : std_logic_vector(15 downto 0);
    variable phase : std_logic;
  begin
    wait for 200 ns;
    for i in 0 to fib_count-1 loop
      if f_req = f_ack then wait until f_req /= f_ack; end if;
      wait for 5 ns;
      value := f_result; phase := f_req;
      assert not is_x(value) report "unknown Fibonacci output" severity failure;
      wait for (5 + ((i * seed) mod 87)) * 1 ns;
      assert value = f_result and phase = f_req report "Fibonacci lost pending result" severity failure;
      write(row_out, to_integer(unsigned(value))); writeline(outputs, row_out);
      f_ack <= phase; wait for 1 ns;
    end loop;
    fib_done <= true; wait;
  end process;
  process begin wait until gcd_done and fib_done; finish; end process;
  process begin wait for 250 ms; assert false report "benchmark timeout" severity failure; end process;
end architecture;
