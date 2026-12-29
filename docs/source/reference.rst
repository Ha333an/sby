.. role:: sby(code)
   :language: sby

Reference for .sby file format
==============================

A ``.sby`` file consists of sections. Each section start with a single-line
section header in square brackets. The order of sections in a ``.sby`` file is
for the most part irrelevant, but by convention the usual order is
:sby:`[tasks]`, :sby:`[options]`, :sby:`[engines]`, :sby:`[script]`,  and
:sby:`[files]`.

Tasks section
-------------

The optional :sby:`[tasks]` section can be used to configure multiple
verification tasks in a single ``.sby`` file. Each line in the :sby:`[tasks]`
section configures one task. For example:

.. code-block:: sby

   [tasks]
   task1 task_1_or_2 task_1_or_3
   task2 task_1_or_2
   task3 task_1_or_3

Each task can be assigned additional group aliases, such as ``task_1_or_2``
and ``task_1_or_3`` in the above example.

One or more tasks can be specified as additional command line arguments when
calling ``sby`` on a ``.sby`` file:

.. code-block:: text

   sby example.sby task2

If no task is specified then all tasks in the :sby:`[tasks]` section are run.

After the :sby:`[tasks]` section individual lines can be specified for specific
tasks or task groups:

.. code-block:: sby

   [options]
   task_1_or_2: mode bmc
   task_1_or_2: depth 100
   task3: mode prove

If the tag ``<taskname>:`` is used on a line by itself then the conditional string
extends until the next conditional block or ``--`` on a line by itself.

.. code-block:: sby

   [options]
   task_1_or_2:
   mode bmc
   depth 100

   task3:
   mode prove
   --

The tag ``~<taskname>:`` can be used for a line or block that should not be used when
the given task is active:

.. code-block:: sby

   [options]
   ~task3:
   mode bmc
   depth 100

   task3:
   mode prove
   --

The following example demonstrates how to configure safety and liveness checks for all
combinations of some host implementations A and B and device implementations X and Y:

.. code-block:: sby

   [tasks]
   prove_hAdX prove hostA deviceX
   prove_hBdX prove hostB deviceX
   prove_hAdY prove hostA deviceY
   prove_hBdY prove hostB deviceY
   live_hAdX live hostA deviceX
   live_hBdX live hostB deviceX
   live_hAdY live hostA deviceY
   live_hBdY live hostB deviceY


   [options]
   prove: mode prove
   live: mode live

   [engines]
   prove: abc pdr
   live: aiger suprove

   [script]
   hostA: read -sv hostA.v
   hostB: read -sv hostB.v
   deviceX: read -sv deviceX.v
   deviceY: read -sv deviceY.v
   ...

The :sby:`[tasks]` section must appear in the ``.sby`` file before the first
``<taskname>:`` or ``~<taskname>:`` tag.

The command ``sby --dumptasks <sby_file>`` prints the list of all tasks defined in
a given ``.sby`` file.

When more than one task is run, ``sby`` prints an overview with the result and the
elapsed time of every task at the end. Results other than ``PASS`` that match the
``expect`` option are marked as expected, a ``PASS`` that doesn't match it is marked
as unexpected. For other results than ``PASS``, the overview also shows the most
important reason if it is known, e.g. the first failed assertion or the error message:

.. code-block:: text

   SBY  Overview of all tasks:
   SBY    good      PASS                  0:00:01
   SBY    bad       FAIL                  0:00:01  failed: top.a_range (step 6) and 1 more
   SBY    broken    ERROR                 0:00:00  Unused option: foo

An error in one task doesn't prevent the other tasks from running.

Note that there is currently no way to specify dependencies on other tasks. For complex flows where such dependencies are needed, consider using separate ``.sby`` files, or a single file with external scripting. For an advanced example which uses tasks and external scripting to implement a multi-stage verification
flow, see `AppNote 130: Multi-Stage Verification
<https://yosyshq.readthedocs.io/projects/ap130>`_.

Options section
---------------

The :sby:`[options]` section contains lines with key-value pairs. The ``mode``
option is mandatory. The possible values for the ``mode`` option are:

========= ===========
Mode      Description
========= ===========
``bmc``   Bounded model check to verify safety properties (``assert(...)`` statements)
``prove`` Unbounded model check to verify safety properties (``assert(...)`` statements)
``live``  Unbounded model check to verify liveness properties (``assert(s_eventually ...)`` statements)
``cover`` Generate set of shortest traces required to reach all cover() statements
``prep``  Prepare the design and write the preprocessed model without running solver engines
========= ===========

..
   ``equiv`` Formal equivalence checking (usually to verify pre- and post-synthesis equivalence)
   ``synth`` Reactive Synthesis (synthesis of circuit from safety properties)

All other options have default values and thus are optional. The available
options are:

+--------------------------+------------+---------------------------------------------------------+
|   Option                 |   Modes    | Description                                             |
+==========================+============+=========================================================+
| ``expect``               |   All      | Expected result as comma-separated list of the tokens   |
|                          |            | ``pass``, ``fail``, ``unknown``, ``error``, and         |
|                          |            | ``timeout``. Unexpected results yield a nonzero return  |
|                          |            | code . Default: ``pass``                                |
+--------------------------+------------+---------------------------------------------------------+
| ``timeout``              |   All      | Timeout in seconds. Default: ``none`` (i.e. no timeout) |
+--------------------------+------------+---------------------------------------------------------+
| ``multiclock``           |   All      | Create a model with multiple clocks and/or asynchronous |
|                          |            | logic. Without this option, a design with more than one |
|                          |            | clock edge is an error. See :ref:`clock-edges`.         |
|                          |            | Values: ``on``, ``off``. Default: ``off``               |
+--------------------------+------------+---------------------------------------------------------+
| ``assume_check``         | ``bmc``,   | Search a step in which the assumptions contradict each  |
|                          | ``prove``  | other, also for the engines that do not notice this. A  |
|                          |            | ``PASS`` then becomes an ``ERROR``.                     |
|                          |            | See :ref:`assume-check`.                                |
|                          |            | Values: ``on``, ``off``. Default: ``on``                |
+--------------------------+------------+---------------------------------------------------------+
| ``assume_check_timeout`` | ``bmc``,   | Seconds to wait for this search when the engines are    |
|                          | ``prove``  | done. Default: ``10``                                   |
+--------------------------+------------+---------------------------------------------------------+
| ``wait``                 |   All      | Instead of terminating when the first engine returns,   |
|                          |            | wait for all engines to return and check for            |
|                          |            | consistency. Values: ``on``, ``off``. Default: ``off``  |
+--------------------------+------------+---------------------------------------------------------+
| ``vcd``                  |   All      | Write VCD traces for counter-example or cover traces.   |
|                          |            | If the design has signals of an enumeration type, like  |
|                          |            | the state of a state machine, there is also a view for  |
|                          |            | GTKWave that shows the names of the values:             |
|                          |            | ``gtkwave engine_0/trace.gtkw``. It works with          |
|                          |            | ``read -formal`` and with VHDL if the script uses       |
|                          |            | ``ghdl --emit-layout`` of a recent GHDL plugin.         |
|                          |            | Values: ``on``, ``off``. Default: ``on``                |
+--------------------------+------------+---------------------------------------------------------+
| ``vcd_sim``              |   All      | When generating VCD traces, use Yosys's ``sim``         |
|                          |            | command. Replaces the engine native VCD output.         |
|                          |            | Values: ``on``, ``off``. Default: ``off``               |
+--------------------------+------------+---------------------------------------------------------+
| ``fst``                  |   All      | Generate FST traces using Yosys's sim command.          |
|                          |            | Values: ``on``, ``off``. Default: ``off``               |
+--------------------------+------------+---------------------------------------------------------+
| ``cycle_width``          |   All      | Cycle width used by Yosys's sim command.                |
|                          |            | Values: even numbers >= 2. Default: ``10``              |
+--------------------------+------------+---------------------------------------------------------+
| ``aigsmt``               |   All      | Which SMT2 solver to use for converting AIGER witnesses |
|                          |            | to counter example traces. Use ``none`` to disable      |
|                          |            | conversion of AIGER witnesses. Default: ``yices``       |
+--------------------------+------------+---------------------------------------------------------+
| ``tbtop``                |   All      | The top module for generated Verilog test benches, as   |
|                          |            | hierarchical path relative to the design top module.    |
+--------------------------+------------+---------------------------------------------------------+
| ``make_model``           |   All      | Force generation of the named formal models. Takes a    |
|                          |            | comma-separated list of model names. For a model        |
|                          |            | ``<name>`` this will generate the                       |
|                          |            | ``model/design_<name>.*`` files within the working      |
|                          |            | directory, even when not required to run the task.      |
+--------------------------+------------+---------------------------------------------------------+
| ``skip_prep``            |   All      | Skip SBY's internal preparation step. Values: ``on``,   |
|                          |            | ``off``. Default: ``off``. For an example of how it can |
|                          |            | be useful to disable the preparation step in complex    |
|                          |            | flows, see `AppNote 130: Multi-Stage Verification       |
|                          |            | <https://yosyshq.readthedocs.io/projects/ap130>`_.      |
+--------------------------+------------+---------------------------------------------------------+
| ``smtc``                 | ``bmc``,   | Pass this ``.smtc`` file to the smtbmc engine. All      |
|                          | ``prove``, | other engines are disabled when this option is used.    |
|                          | ``cover``  | Default: None                                           |
+--------------------------+------------+---------------------------------------------------------+
| ``depth``                | ``bmc``,   | Depth of the bounded model check. Only the specified    |
|                          | ``cover``  | number of cycles are considered. Default: ``20``        |
|                          +------------+---------------------------------------------------------+
|                          | ``prove``  | Depth for the k-induction performed by the ``smtbmc``   |
|                          |            | engine. Other engines ignore this option in ``prove``   |
|                          |            | mode. Default: ``20``                                   |
+--------------------------+------------+---------------------------------------------------------+
| ``skip``                 | ``bmc``,   | Skip the specified number of time steps. Only valid     |
|                          | ``cover``  | with smtbmc engine. All other engines are disabled when |
|                          |            | this option is used. Default: None                      |
+--------------------------+------------+---------------------------------------------------------+
| ``append``               | ``bmc``,   | When generating a counter-example trace, add the        |
|                          | ``prove``, | specified number of cycles at the end of the trace.     |
|                          | ``cover``  | Default: ``0``                                          |
+--------------------------+------------+---------------------------------------------------------+
| ``append_assume``        | ``bmc``,   | Uphold assumptions when appending cycles at the end of  |
|                          | ``prove``, | the trace. Depending on the engine and options used     |
|                          | ``cover``  | this may be implicitly on or not supported (as          |
|                          |            | indicated in SBY's log output).                         |
|                          |            | Values: ``on``, ``off``. Default: ``on``                |
+--------------------------+------------+---------------------------------------------------------+
| ``cover_assert``         | ``cover``  | Check for assertion properties during ``cover`` mode.   |
|                          |            | Values: ``on``, ``off``. Default: ``off``               |
+--------------------------+------------+---------------------------------------------------------+
| ``vacuity``              | ``bmc``,   | Search assertions whose condition is never true, such   |
|                          | ``prove``, | as the left side of an implication, and name them in    |
|                          | ``live``   | the summary. ``error``: a passing task fails for a      |
|                          |            | condition which can never be true, and is unknown for   |
|                          |            | one which is only not reached. See :ref:`vacuity`.      |
|                          |            | Values: ``off``, ``on``, ``error``. Default: ``off``    |
+--------------------------+------------+---------------------------------------------------------+
| ``vacuity_depth``        | ``bmc``,   | Steps searched for a condition. Default: ``20``         |
|                          | ``prove``, |                                                         |
|                          | ``live``   |                                                         |
+--------------------------+------------+---------------------------------------------------------+
| ``vacuity_timeout``      | ``bmc``,   | Seconds for each search. Default: ``60``                |
|                          | ``prove``, |                                                         |
|                          | ``live``   |                                                         |
+--------------------------+------------+---------------------------------------------------------+

.. _clock-edges:

Designs with more than one clock
--------------------------------

With ``multiclock off`` all registers change in the same step, whatever their
clock is. This is right for a design with a single clock edge. With two clocks
it can hide a fault: the assertion below fails with ``multiclock on``, but
passes if both clocks always change together.

.. code-block:: systemverilog

   module two (input clk_a, clk_b);
       reg a = 0, b = 0;
       always @(posedge clk_a) a <= !a;
       always @(posedge clk_b) b <= !b;
       always @(posedge clk_a) assert (a == b);
   endmodule

SBY therefore stops with an error if the design has more than one clock edge
and the option ``multiclock`` is not in the ``.sby`` file:

.. code-block:: text

   ERROR: The design uses 2 different clock edges (posedge clk_a, posedge clk_b), but the option multiclock is not set.
   Use 'multiclock on', or 'multiclock off' if all registers are meant to change in the same step.

Clocks are followed through submodules, buffers and inverters. A gated or
divided clock is a clock of its own, and so is the other edge of the same
clock. A clock with a constant value doesn't count. There is no check with
``skip_prep on``.

To correct an existing ``.sby`` file, add one of these lines to the
:sby:`[options]` section:

``multiclock on``
   The clocks are independent of each other. A clock cycle now needs at least
   two steps, one for each edge, so ``depth`` has to be at least twice as large
   for the same number of cycles. If the clocks have a known relation, describe
   it with assumptions, see :ref:`Global Clock`.

``multiclock off``
   All registers change in the same step, as in earlier versions. Use this only
   if that is right for the design. A signal that is used with both edges is
   still an error, use ``multiclock on`` for it.

.. _assume-check:

Assumptions which contradict each other
---------------------------------------

If no input can satisfy all assumptions in some step, there is no trace beyond
it, and every assertion holds from there on. A ``PASS`` then says nothing about
these steps:

.. code-block:: systemverilog

   assume (count != 4 || a);
   assume (count != 4 || !a);   // no trace gets to count == 4

The engine ``smtbmc`` checks this itself and returns an error, unless it is used
with ``--nopresat``. For the engines ``abc``, ``aiger`` and ``btor``, and for
``smtbmc --induction``, SBY searches such a step in parallel to the engines, in
the modes ``bmc`` and ``prove`` and only if the design has assumptions:

.. code-block:: text

   WARNING: The assumptions contradict each other in step 4: from there on every assertion holds.
   ERROR instead of PASS because the assumptions are contradictory

- A ``PASS`` becomes an ``ERROR``. A ``FAIL`` or ``UNKNOWN`` does not change, but
  the summary has the warning if the contradiction was found.
- The search covers the first ``depth`` steps, also in mode ``prove``. A
  contradiction in a later step is not found.
- When the engines are done, SBY waits at most ``assume_check_timeout`` seconds
  for the search. If that is not enough, the ``PASS`` stays, with a warning that
  tells up to which step the assumptions were checked.

If an existing ``.sby`` file now returns this error, correct the assumptions; the
step in the message shows where to look. ``assume_check off`` turns the search
off.

.. _vacuity:

Assertions which check nothing
------------------------------

An assertion passes trivially if its condition is never true. With
``vacuity on`` SBY searches the condition of each assertion: the left side of
an implication in PSL (GHDL) and of ``|->`` and ``|=>``, or the ``if`` around
an immediate assertion.

.. code-block:: text

   vacuity: 3 assertions, 1 with a reachable condition, 0 without a condition to examine, 2 which may check nothing:
     ruled_out at orchard.sv:12.5-12.40: its condition can never be true, because of the assumptions
     slow at orchard.sv:13.5-13.38: its condition is not reached within 20 steps (NOT proven impossible)

Only a condition proven by ``abc pdr`` to be never true is called impossible.
Assertions without a condition, like ``assert (pears <= 5)``, are only counted.
For an ``assert`` statement of VHDL inside of an ``if`` or ``case`` of a clocked
process the condition is the one of the branch. A ``report`` statement there is
only counted: a branch which is never reached is what one wants for it.
Where the right side of ``|->`` or ``|=>`` is a sequence, the left side can't
always be told apart in the netlist; such an assertion is listed as not checked.
Properties with ``eventually!`` are only examined in mode ``live``, the only one
which checks them.

Cancelledby section
-------------------

At times it may be desirable for one task to be able to stop another task early,
such as when a ``prove`` task and a ``bmc`` task are testing the same properties
and the ``prove`` task finishes first, making the ``bmc`` task redundant.  This
is where the optional ``[cancelledby]`` section comes in.  Each line corresponds
to the name of a task which, if finished, will cancel the current task.  No
distinction is made for whether the task finished successfully, only that
it is finished.  Remember that tags can be used to control which tasks contain a
given configuration line.

Example:

.. code-block:: sby

   [cancelledby]
   task1:
   task2
   task3

   task2:
   task3
   task4

In this example, ``task1`` can be cancelled by ``task2`` or ``task3``, while
``task2`` can be cancelled by ``task3`` or ``task4``.  If ``task4`` is the first
to finish, then ``task2`` will be cancelled, which in turn leads to ``task1``
being cancelled.  A task can only be cancelled if it has not yet finished, and
will check the finished tasks before starting and periodically while the
attached engines are running.

Normally, only the current taskloop is checked for finished tasks.  This means
that intertask cancellations are not possible across separate SBY invocations or
when using the ``--sequential`` flag.  By providing SBY with the
``--statuscancels`` flag however the status database will be used, allowing
tasks to be cancelled independently of taskloop.  Note that this also means that
a task may be cancelled by a previous invocation unless ``--statusreset`` is
called first.

Example:

.. code-block:: shell

   sby $sbyfile --statusreset
   sby $sbyfile a b &
   sby $sbyfile c d --statuscancels

In this example, the ``a`` and ``b`` tasks can only be cancelled by each other,
while the ``c`` and ``d`` tasks can be cancelled by any task.

Engines section
---------------

The ``[engines]`` section configures which engines should be used to solve the
given problem. Each line in the ``[engines]`` section specifies one engine. When
more than one engine is specified then the result returned by the first engine
to finish is used.

Each engine configuration consists of an engine name followed by engine options,
usually followed by a solver name and solver options.

Example:

.. code-block:: sby

   [engines]
   smtbmc --syn --nopresat z3 rewriter.cache_all=true opt.enable_sat=true
   abc sim3 -W 15

In the first line ``smtbmc`` is the engine, ``--syn --nopresat`` are engine options,
``z3`` is the solver, and ``rewriter.cache_all=true opt.enable_sat=true`` are
solver options.

In the 2nd line ``abc`` is the engine, there are no engine options, ``sim3`` is the
solver, and ``-W 15`` are solver options.

The following mode/engine/solver combinations are currently supported:

+-----------+--------------------------+
| Mode      | Engine                   |
+===========+==========================+
| ``bmc``   | ``smtbmc [all solvers]`` |
|           |                          |
|           | ``btor btormc``          |
|           |                          |
|           | ``btor pono``            |
|           |                          |
|           | ``btor rIC3``            |
|           |                          |
|           | ``abc bmc3``             |
|           |                          |
|           | ``abc sim3``             |
|           |                          |
|           | ``aiger aigbmc``         |
|           |                          |
|           | ``aiger rIC3``           |
+-----------+--------------------------+
| ``prove`` | ``smtbmc [all solvers]`` |
|           |                          |
|           | ``abc pdr``              |
|           |                          |
|           | ``aiger avy``            |
|           |                          |
|           | ``aiger suprove``        |
|           |                          |
|           | ``aiger rIC3``           |
|           |                          |
|           | ``btor rIC3``            |
+-----------+--------------------------+
| ``cover`` | ``smtbmc [all solvers]`` |
|           |                          |
|           | ``btor btormc``          |
+-----------+--------------------------+
| ``live``  | ``aiger suprove``        |
+-----------+--------------------------+

``smtbmc`` engine
~~~~~~~~~~~~~~~~~

The ``smtbmc`` engine supports the ``bmc``, ``prove``, and ``cover`` modes and supports
the following options:

+------------------+---------------------------------------------------------+
|   Option         | Description                                             |
+==================+=========================================================+
| ``--nomem``      | Don't use the SMT theory of arrays to model memories.   |
|                  | Instead synthesize memories to registers and address    |
|                  | logic.                                                  |
+------------------+---------------------------------------------------------+
| ``--syn``        | Synthesize the circuit to a gate-level representation   |
|                  | instead of using word-level SMT operators. This also    |
|                  | runs some low-level logic optimization on the circuit.  |
+------------------+---------------------------------------------------------+
| ``--stbv``       | Use large bit vectors (instead of uninterpreted         |
|                  | functions) to represent the circuit state.              |
+------------------+---------------------------------------------------------+
| ``--stdt``       | Use SMT-LIB 2.6 datatypes to represent states.          |
+------------------+---------------------------------------------------------+
| ``--nopresat``   | Do not run "presat" SMT queries that make sure that     |
|                  | assumptions are non-conflicting (and potentially        |
|                  | warmup the SMT solver).                                 |
+------------------+---------------------------------------------------------+
| ``--keep-going`` | In BMC mode, continue after the first failed assertion  |
|                  | and report further failed assertions. In prove mode,    |
|                  | ``--keep-going`` is currently only supported with       |
|                  | ``abc pdr`` (see the ``abc`` engine section below).     |
+------------------+---------------------------------------------------------+
| ``--unroll``,    | Disable/enable unrolling of the SMT problem. The        |
| ``--nounroll``   | default value depends on the solver being used.         |
+------------------+---------------------------------------------------------+
| ``--dumpsmt2``   | Write the SMT2 trace to an additional output file.      |
|                  | (Useful for benchmarking and troubleshooting.)          |
+------------------+---------------------------------------------------------+
| ``--progress``   | Enable Yosys-SMTBMC timer display.                      |
+------------------+---------------------------------------------------------+

Any SMT2 solver that is compatible with ``yosys-smtbmc`` can be passed as
argument to the ``smtbmc`` engine. The solver options are passed to the solver
as additional command line options.

The following solvers are currently supported by ``yosys-smtbmc``:

* yices
* boolector
* bitwuzla
* z3
* mathsat
* cvc4
* cvc5

Any additional options after ``--`` are passed to ``yosys-smtbmc`` as-is.

``btor`` engine
~~~~~~~~~~~~~~~

The ``btor`` engine supports hardware modelcheckers that accept btor2 files.
The engine supports no engine options and supports the following solvers:

+-------------------------------+---------------------------------+
|   Solver                      |   Modes                         |
+===============================+=================================+
| ``btormc``                    |   ``bmc``, ``cover``            |
+-------------------------------+---------------------------------+
| ``pono``                      |   ``bmc``                       |
+-------------------------------+---------------------------------+
| ``rIC3``                      |   ``bmc``, ``prove``            |
+-------------------------------+---------------------------------+

Solver options are passed to the solver as additional command line options.

``aiger`` engine
~~~~~~~~~~~~~~~~

The ``aiger`` engine is a generic front-end for hardware modelcheckers that are capable
of processing AIGER files. The engine supports no engine options and supports the following
solvers:

+-------------------------------+---------------------------------+
|   Solver                      |   Modes                         |
+===============================+=================================+
| ``suprove``                   |   ``prove``, ``live``           |
+-------------------------------+---------------------------------+
| ``avy``                       |   ``prove``                     |
+-------------------------------+---------------------------------+
| ``rIC3``                      |   ``bmc``, ``prove``            |
+-------------------------------+---------------------------------+
| ``aigbmc``                    |   ``bmc``                       |
+-------------------------------+---------------------------------+

Solver options are passed to the solver as additional command line options.

``abc`` engine
~~~~~~~~~~~~~~

The ``abc`` engine is a front-end for the functionality in Berkeley ABC. It
supports the following solvers:

+------------+-----------------+---------------------------------+
|   Solver   |   Modes         |   ABC Command                   |
+============+=================+=================================+
| ``bmc3``   |  ``bmc``        |  ``bmc3 -F <depth> -v``         |
+------------+-----------------+---------------------------------+
| ``sim3``   |  ``bmc``        |  ``sim3 -F <depth> -v``         |
+------------+-----------------+---------------------------------+
| ``pdr``    |  ``prove``      |  ``pdr``                        |
+------------+-----------------+---------------------------------+

Solver options are passed as additional arguments to the ABC command
implementing the solver.

When using the ``pdr`` solver, the ``abc`` engine supports the following
engine option (currently the only engine option available for ``abc``):

+------------------+---------------------------------------------------------+
|   Option         | Description                                             |
+==================+=========================================================+
| ``--keep-going`` | Continue after the first proven or failed assertion and |
|                  | report individual per-property results, rather than a   |
|                  | single global result.                                   |
+------------------+---------------------------------------------------------+

Example:

.. code-block:: sby

   [engines]
   abc --keep-going pdr

``itp`` engine
~~~~~~~~~~~~~~

The ``itp`` engine implements interpolation-based model checking using Craig
interpolants extracted from SAT resolution proofs. It uses the external
`itp-bmc <https://github.com/inquisitour/itp-bmc>`_ tool.

Supported modes: ``prove``, ``bmc``

**Installation:**

Install the ``itp-bmc`` binary to PATH:

.. code-block:: bash

   git clone https://github.com/inquisitour/itp-bmc.git
   cd itp-bmc
   make
   sudo cp bmc /usr/local/bin/itp-bmc

Or set the ``ITP_BMC`` environment variable, or use the ``--itp-bmc`` command-line flag to specify the path directly.

**Engine arguments:**

.. code-block:: sby

   [engines]
   itp <bound> <skip>

+------------+--------------------------------------------------------------+
|  Argument  | Description                                                  |
+============+==============================================================+
| ``bound``  | Maximum unrolling depth. Default: value of ``depth`` option  |
+------------+--------------------------------------------------------------+
| ``skip``   | Number of initial timeframes to skip before checking bad     |
|            | states. Useful for designs requiring reset cycles.           |
|            | Default: value of ``skip`` option or 0                       |
+------------+--------------------------------------------------------------+

**Example:**

.. code-block:: sby

   [options]
   mode prove

   [engines]
   itp 20 0

For designs requiring reset cycles (e.g. riscv-formal):

.. code-block:: sby

   [engines]
   itp 15 10

.. note::

   The ``itp`` engine does not currently produce counterexample witness
   traces. When a property violation is found, only FAIL status is reported.

``none`` engine
~~~~~~~~~~~~~~~

The ``none`` engine does not run any solver. It can be used together with the
``make_model`` option to manually generate any model supported by one of the
other engines. This makes it easier to use the same models outside of ``sby``.


Script section
--------------

The :sby:`[script]` section contains the Yosys script that reads and elaborates
the design under test. For example, for a simple project contained in a single
design file ``mytest.sv`` with the top-module ``mytest``:

.. code-block:: sby

   [script]
   read -sv mytest.sv
   prep -top mytest

Or explicitly using the Verific SystemVerilog parser (default for ``read -sv``
when Yosys is built with Verific support):

.. code-block:: sby

   [script]
   verific -sv mytest.sv
   verific -import mytest
   prep -top mytest

Or explicitly using the native Yosys Verilog parser (default for ``read -sv``
when Yosys is not built with Verific support):

.. code-block:: sby

   [script]
   read_verilog -sv mytest.sv
   prep -top mytest

Run ``yosys`` in a terminal window and enter ``help`` on the Yosys prompt
for a command list. Run ``help <command>`` for a detailed description of the
command, for example ``help prep``.


Files section
-------------

The files section lists the source files for the proof, meaning all the
files Yosys will need to access when reading the design, including for
example data files for ``$readmemh`` and ``$readmemb``.

``sby`` copies these files to ``<outdir>/src/`` before running the Yosys
script. When the Yosys script is executed, it will use the copies in
``<outdir>/src/``. (Alternatively absolute filenames can be used in the
Yosys script for files not listed in the files section.)

For example:

.. code-block:: sby

   [files]
   top.sv
   ../common/defines.vh
   /data/prj42/modules/foobar.sv

Will copy these files as ``top.sv``, ``defines.vh``, and ``foobar.sv``
to ``<outdir>/src/``.

Relative paths are looked up in the current directory first. Files that don't
exist there are searched for relative to the directory of the ``.sby`` file.

If the name of the file in ``<outdir>/src/`` should be different from the
basename of the specified file, then the new file name can be specified before
the source file name. For example:

.. code-block:: sby

   [files]
   top.sv
   defines.vh ../common/defines_footest.vh
   foo/bar.sv /data/prj42/modules/foobar.sv

File sections
-------------

File sections can be used to create additional files in ``<outdir>/src/`` from
the literal content of the :sby:`[file <filename>]` section ("here document").
For example:

.. code-block:: sby

   [file params.vh]
   `define RESET_LEN 42
   `define FAULT_CYCLE 57

Pycode blocks
-------------

Blocks enclosed in ``--pycode-begin--`` and ``--pycode-end--`` lines are interpreted
as Python code. The function ``output(line)`` can be used to add configuration
file lines from the python code. The variable ``task`` contains the current task name,
if any, and ``None`` otherwise. The variable ``tags`` contains a set of all tags
associated with the current task.

.. code-block:: sby

   [tasks]
   --pycode-begin--
   for uut in "rotate reflect".split():
     for op in "SRL SRA SLL SRO SLO ROR ROL FSR FSL".split():
       output("%s_%s %s %s" % (uut, op, uut, op))
   --pycode-end--

   ...

   [script]
   --pycode-begin--
   for op in "SRL SRA SLL SRO SLO ROR ROL FSR FSL".split():
     if op in tags:
       output("read -define %s" % op)
   --pycode-end--
   rotate: read -define UUT=shifter_rotate
   reflect: read -define UUT=shifter_reflect
   read -sv test.v
   read -sv shifter_reflect.v
   read -sv shifter_rotate.v
   prep -top test

   ...

The command ``sby --dumpcfg <sby_file>`` can be used to print the configuration without
specialization for any particular task, and ``sby --dumpcfg <sby_file> <task_name>`` can
be used to print the configuration with specialization for a particular task.
