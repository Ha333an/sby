> [!NOTE]
> **This is a personal fork of [SBY](https://github.com/YosysHQ/sby), not an official YosysHQ version.**
> It contains extra fixes. YosysHQ does not maintain or support it.
> Please report problems with this version here, and not to YosysHQ, unless they also occur in the official version.

## What is different in the branch `fixes`

Based on the official version of 2026-11-16 (b21f778).

- **Clearer results:** an overview of all tasks, the names of the failed assertions also with the `btor` engines, and a
  failed induction is no longer reported as a failed assertion.
- **Warnings for checks that check nothing:** for example a mode that ignores some of the properties, or invalid engine
  options.
- **No false `PASS` with several clocks:** a design with more than one clock edge is an error if the `.sby` file has no
  `multiclock` line. Add `multiclock on`, or `multiclock off` to keep the old behaviour. See
  [the reference](docs/source/reference.rst#designs-with-more-than-one-clock).
- **No false `PASS` with contradictory assumptions:** this is now an error with all engines, not only with `smtbmc`. See
  [the reference](docs/source/reference.rst#assumptions-which-contradict-each-other) for `assume_check`.
- **Status of the tasks:** running a single task again keeps the status of the other tasks.
- **Waveforms:** views for GTKWave with the names of enumeration values.
- **Input files:** source files are found relative to the `.sby` file; fixes for inout ports and for `z` bits.
- **Other fixes:** `--autotune`, `--dumpfiles`, `--dumptaskinfo`, liveness properties, options of the `abc` engine,
  crashes with unusual input, Ctrl-C with the option `wait`.

To get this version:

```
git clone -b fixes https://github.com/Ha333an/sby.git
```

Use it together with the branch `sva` of https://github.com/Ha333an/yosys. With the official Yosys, the names of the
failed assertions are not complete with the `btor` engines, and some of the new tests fail. A few tests with memories
also need a corrected `btorsim`, which is not included here.

The license is the same as that of the official project. The official README follows.

---

SBY is a front-end driver program for [Yosys](https://yosyshq.net/yosys/)-based formal hardware verification flows. See [https://yosyshq.readthedocs.io/projects/sby/](https://yosyshq.readthedocs.io/projects/sby/) for documentation on how to use SBY.

SBY itself is licensed under the ISC license, note that the solvers and other components used by SBY come with their own license terms. There is some more details in the ["Selecting the right engine" section of the documentation](https://yosyshq.readthedocs.io/projects/sby/en/latest/quickstart.html#selecting-the-right-engine).

---

SBY is part of the [Tabby CAD Suite](https://www.yosyshq.com/tabby-cad-datasheet) and the [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build)! The easiest way to use SBY is to install the binary software suite, which contains all required dependencies, including all supported solvers.

* [Contact YosysHQ](https://www.yosyshq.com/contact) for a [Tabby CAD Suite](https://www.yosyshq.com/tabby-cad-datasheet) Evaluation License and download link
* OR go to https://github.com/YosysHQ/oss-cad-suite-build/releases to download the free OSS CAD Suite
* Follow the [Install Instructions on GitHub](https://github.com/YosysHQ/oss-cad-suite-build#installation)

Make sure to get a Tabby CAD Suite Evaluation License for extensive SystemVerilog Assertion (SVA) support, as well as industry-grade SystemVerilog and VHDL parsers!

For more information about the difference between Tabby CAD Suite and the OSS CAD Suite, please visit https://www.yosyshq.com/tabby-cad-datasheet.

## Tools

* [tools/proof-report](tools/proof-report): one short report about the assertions of a `.sby` file: which ones check nothing, what is proven or open, and which changes of the design no assertion notices.
