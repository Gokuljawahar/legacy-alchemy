# Languages outside the catalog

`src/legacy_alchemy/languages/catalog.toml` lists only tiers 1 to 3 of section 1 of
[`ARCHITECTURE.md`](ARCHITECTURE.md): COBOL with copybooks and JCL, PowerBuilder with
DataWindow, PL/SQL, VB6, RPG with CL and DDS, and PL/I. A language is listed in the
product only when it works or is being worked on.

This page keeps what was known about the other languages when they were taken out of
the catalog (prompt 02b, 2026-12-24), so a contributor can start here. To bring one
back, follow [`.agents/skills/add-language/SKILL.md`](../.agents/skills/add-language/SKILL.md):
a catalog entry, a query file and fixtures. None of them had a query file.

"Lines in error" is the share of source lines inside tree-sitter `ERROR` nodes on the
open-source samples named. It was measured once and not repeated.

## Languages with a grammar

| Language | Extensions | Grammar (pinned commit, licence) | Lines in error |
|---|---|---|---|
| SAP ABAP | `.abap` | [kennyhml/tree-sitter-abap](https://github.com/kennyhml/tree-sitter-abap) `360e0c13383c4ea4c3f624cb7f4f6d8af58de8ed`, MIT | 1.5% on abap2xlsx (105 objects, 45k lines) |
| Delphi / Object Pascal | `.pas` `.dpr` `.dpk` `.pp` `.lpr` | [Isopod/tree-sitter-pascal](https://github.com/Isopod/tree-sitter-pascal) `3a274dce7346b7d5e3238ff7450e0a45c0701d78`, MIT | 0.6% on stascorp/rdpwrap |
| Progress OpenEdge ABL (4GL) | `.p` `.w` `.i` | [usagi-coffee/tree-sitter-abl](https://github.com/usagi-coffee/tree-sitter-abl) `0caa50726a3006eba419eabc30892d0d7944cd86`, MIT | not measured: the grammar builds, but no public business application was tested |
| IBM High Level Assembler | `.asm` `.mlc` `.alc` `.mac` `.hlasm` | [janus-llm/tree-sitter-ibmhlasm](https://github.com/janus-llm/tree-sitter-ibmhlasm) `5f7ef6f2c4628f46fb5155eb1ac59df5e8de8ee6`, Apache-2.0 | 34.6% on CardDemo and moshix/mvs; macro-heavy code parses poorly |
| Fortran | `.f` `.for` `.f77` `.ftn` `.f90` `.f95` `.f03` `.f08` | [stadelmanma/tree-sitter-fortran](https://github.com/stadelmanma/tree-sitter-fortran) `d05165a6f0bd044ba1f89865927a752dd5168e66`, MIT | 74% on LAPACK: the grammar targets free form, and fixed-form F77 parses poorly |
| Ada | `.adb` `.ads` `.ada` | [briot/tree-sitter-ada](https://github.com/briot/tree-sitter-ada) `b1d2035a83c43c0c66bf249ef8188ddfd12b9ca0`, MIT | not measured: the grammar builds, but no real codebase was tested |

The Delphi entry used this `content_pattern`, because `.pp` and `.pas` are shared with
other tools:

```
(?im)^\s*(unit|program|library|package|interface|implementation|uses|procedure|function|type|var|const|\{\$)\b
```

## Languages without a usable open-source grammar

The catalog listed these as `[unsupported.*]`, so their files were counted and hashed
but not parsed. They are no longer recognised at all.

| Language | Extensions | Why it was not parsed |
|---|---|---|
| Software AG Natural (Adabas) | `.nsp` `.nsn` `.nss` `.nsl` `.nsa` `.nsg` `.nsh` `.nsm` `.nsc` `.nst` | No open-source grammar found. |
| CA Easytrieve | `.ezt` `.ezy` | No open-source grammar found. |
| REXX | `.rexx` `.rex` `.exec` | No open-source tree-sitter grammar found. |
| Informix 4GL | `.4gl` `.per` | No open-source grammar found. |
| Oracle Forms / Reports | `.fmb` `.fmt` `.mmb` `.pll` `.rdf` | Binary formats; convert `.fmb` to `.fmt` or XML with Oracle tools first. |
| Clipper / Visual FoxPro / xBase | `.prg` `.ch` `.scx` `.vcx` `.frx` | No open-source grammar found. |
| MUMPS / M (InterSystems Caché) | `.mumps` `.int` `.ro` | No open-source grammar found. `.m` is shared with Objective-C and MATLAB and was not claimed. |
| VBScript / Classic ASP | `.vbs` `.asp` | No dedicated grammar evaluated yet. |
| CICS BMS maps (assembler macros) | `.bms` | Screen definitions; meant to be indexed as targets of CICS SEND and RECEIVE MAPSET. |

## Not legacy languages

Python, Java and C#/.NET are what systems are migrated to, so they are never parsed.
`legacy-alchemy index` does not index Python files and says that they are not a legacy
language. Python was a source language until prompt 02b.
