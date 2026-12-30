# /// script
# requires-python = ">=3.15"
# dependencies = ["oidc-provider-mock==0.4.8", "authlib<1.10"]
# ///
"""The test identity provider's program, run in an environment of its own.

oidc-provider-mock 0.4.8 cannot issue an authorization code with Authlib 1.10, which must not hold calcify back.
After changing the dependencies above, run `uv lock --script` on this file.
"""

import runpy

# Run by name rather than imported: the package isn't installed where the type checker looks.
_ = runpy.run_module('oidc_provider_mock', run_name='__main__', alter_sys=True)
