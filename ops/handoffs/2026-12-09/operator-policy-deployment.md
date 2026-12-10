# Operator policy deployment • December 9, 2026 (Mountain Time)

Issue #42, PR #43. Merged d37fb8e459185d52e6faf82a6ba749839ee6b99f into feat/console-settings. Both running images use tested head a29c065471f0da29ca2d0fe1c78b265f4e164066.

## Using Policy

Open https://router.launchcollective.org/policy after signing in. Select a client and a daily USD warning amount. Preview it, then confirm the console password to apply. The governor records the warning when its accounting-day spend reaches the threshold during an alert evaluation. This setting does not stop traffic or edit the existing steering budget.

For a routing preference, select a client, task (or wildcard), and enabled model. Preview the change. Enter a sample request and that client's API key to run a shadow test. The preview reports the task, model, data class and skip reasons. The key is used for that request. Apply explicitly with the console password. New rules take first priority. Matching rules can promote eligible candidates within the leading lane and quality constraint. Explicit pins, sticky selection, and existing protections retain precedence.

To undo changes, choose an earlier revision and preview and apply the rollback. Revision 0 restores the empty policy. Rollback creates another revision and restores both rules and warnings together. Stale revisions are rejected. No operational thresholds or model preferences were applied during the production verification.

## Verification

GitHub Actions run 48463385662 passed 1,228 tests with one warning. Authenticated Chromium tests at 1440×900 and 390×844 created and applied a warning and a rule, rolled both back, and checked document width. Gateway tests covered shadow isolation, warning emission, and lane/quality/hold-out restrictions.

On the public host, BrowserOS tab 257 reached the authenticated dashboard with three metric cards at both sizes. The deployed Policy page and rule preview rendered at both sizes without page-level horizontal overflow. Both displayed Test route without inference and Apply revision in the rule preview. A live warning preview for Hermes at USD 1.25 returned the expected amount. No client key was supplied for a production shadow call and no production revision was applied. The sign-in flow passed in isolated Chromium tests; the existing signed-in production session survived the update.

## Deployment and rollback

VM103 endpoint 8, console stack 19. The gateway and console were independently reported healthy after rollout. Tagged layers were built on the existing gateway v0.14.0 and console 910b9d0 base images. Policy state is separate from keys and router inventory. The console writes /operator-policy/policy.sqlite. The gateway reads the same file at /app/state/operator-policy/policy.sqlite.

Host release directory: /root/sovereign-router-v05/releases/policy-a29c0654. Original and current Portainer stack definitions: console.before.yaml and console.active.yaml. For a console rollback, redeploy console.before.yaml to existing stack 19 with its current data volumes. The gateway project uses an additional Compose override. Include it on subsequent gateway deployments:

    cd /root/sovereign-router-v05/deploy
    docker compose -p sovereign-router-v05 -f docker-compose.v05.yml -f docker-compose.override.yml -f operator-policy.override.yml up -d --no-deps --no-build gateway

To restore the previous gateway, run the same command without -f operator-policy.override.yml, verify /health and reload nginx after configuration validation. Keep the policy database for recovery. To roll back a policy preference alone use the dashboard revision control.

CI: https://github.com/jmason84/SovereignRouter/actions/runs/48463385662
Implementation: https://github.com/jmason84/SovereignRouter/pull/43
