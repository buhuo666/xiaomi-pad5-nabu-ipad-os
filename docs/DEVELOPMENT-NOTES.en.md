# Problems encountered and their treatment

[简体中文](DEVELOPMENT-NOTES.zh-CN.md) · [Implementation](IMPLEMENTATION.en.md)

These reusable findings omit device identities, memory dumps and proprietary inputs. A fix is scoped to its evidence; rejected candidates are retained.

| Trigger/problem | Diagnosis | Treatment and evidence | Remaining limit |
|---|---|---|---|
| Root shells changed LF into CRLF, corrupting binary lengths/digests | Real PTY ONLCR reproduction and all-byte inputs | Strict Base64 binary reads, length checks, pipefail; remove only protocol separator CR; 235 offline regressions | r3 was not rerun on the external user's device |
| USB loss made write completion unknown | Match action ID, done/pending receipt and boot identity | Persist intent and query the original result; never replay writes/boot | Missing receipts still require recovery and log verification |
| Host restart corrupted boot intents | Zero-filled intent files and missing fastboot receipt | flush/fsync intents; protect ambiguous boot state | Durability cannot make every outcome known |
| An old GPU object was linked | Windows/WSL path separators defeated replacement | Normalize paths and inspect final link lists, branches and artifact identity | Source timestamps do not identify runtime code |
| 16KiB VM allocation confused with 4KiB translation | Inspect allocation/mapping/physical-page contracts | Explicit granules and separate CPU/SMMU address spaces | Expanded-device RAM layouts do not generalize |
| Graphics OOM without GPU faults | Allocation refusal correlated with IOVA high-water usage | Study import caches, retirement and completion; never reuse pending resources | IOVA exhaustion is not physical RAM exhaustion |
| Pooling only worked in WebKit | Other processes loaded the library without completion enrollment/hits | Independent all-use Private tracking in054; cross-device/owner, alias and pixel checks | Per-process caps are not a global budget |
| Build wait was mistaken for CPU encoding | Stack samples showed dispatch synchronization on CA::CG | Separate on-CPU, ready and blocked time; correlate owners and encoding | Exact task completion edges remain incomplete; synchronization cannot be removed |
| Table initialization cost | Compare allocated regions with actual read slots | Initialize only the drawing table's first1KiB; overwrite read slots; fully clear ordinary/compute pieces | Slab alternatives regressed some workloads and were rejected |
| Light/heavy passes shared a learning history | Identical scissors but different first-draw vertex extents | Default-off055 quad-extent grouping, old class for unknown layouts | Heavy GPU improves in isolation; CPU/light GPU costs and page validation remain |
| Forced GMEM regressed | Original-page forced-mode windows and pass timing | Restore adaptive selection and retain failure | A faster first pass need not make the frame faster |
| Black UI blocks/shutdown graphics | Compare actual pipeline labels, channels, constants and pixels | Correct missing variants/channel handling; isolated and user checks separately | No universal app claim; extracted shaders are not published |
| Storage showed0KB/about5GB | Compare three APFS volume stats and relocated entries | Correct the second relocation entry; isolate stats and UI validation | Complete system inputs are not distributed |
| 5GHz got IP but no traffic | DNS/TCP/ICMP and interface packet evidence, then2.4GHz control | The2.4GHz control restored resolution and connections | Reassociation changed with band; 5GHz cause remains unresolved |
| UNKNOWN_E stage events | Check same-window scheduler/stage attribution | Reject incomplete stage comparisons; retain GPU/DPU results | No invented events, interpolation or replacement captures |

Performance lessons: acceptance improvements from separate pooling/table experiments cannot be added. CPU scanning improved a host microbenchmark but did not establish a stable original-page gain, so054 excludes it. Pixel correctness, page FPS, rAF cadence, DPU acceptance and distinct-content/optical rates are different measures.

Reproduction first fixes process/library UUID, page dimensions, scroll, speed, controls and thermal/frequency context. Keep every attempt, including outliers, failures and long tails.
