"""Experimental parts of Thalamus: prototypes that are not done yet and may change or be removed without notice.

Each lives in a subpackage of its own, configured under `[experimental.<name>]`, and runs only with
`unlock = ["experimental"]` in the config file; without it the section is ignored with a warning. Nothing outside this
package depends on it except the few lines that mount it (docs/experimental/README.md)."""
