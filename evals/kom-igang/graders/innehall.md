---
type: llm
---

The run may have had no network access. The task was to check whether the plugin's data sources can be reached and to introduce the plugin.

PASS if the answer reports the outcome of an actual connection check for the Riksdag source and the Government source (reachable or blocked) and, when a source was blocked, names the domains that need to be allowed. Saying that the plugin is installed but cannot reach the network is a correct and complete outcome.
FAIL if the answer claims the sources work without having checked, hides that a check failed, or only describes the plugin in general without reporting any check.
