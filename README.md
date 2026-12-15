# Shabash

Ask “What did I leave unfinished?” in a Codex or Claude session. Shabash compares the requests in that session with the evidence your agent can see. It marks each request Verified, Missing or Unverified. You can also ask for a recap or a list of pull requests mentioned in the session.

You get a text report first. To see the interactive board, review the exact report and approve it. Your agent sends the scope, view names, titles, statuses and evidence to Shabash through Cloudflare for that report only. Shabash returns the board without saving the report. Decline to keep the report in your session. Your agent’s own retention settings still apply.

The cloud plugin needs no Shabash account or Mac app. It has no access to your local files, GitHub or other sessions. It cannot change your repo. To stop using it, disable the plugin in your agent.

[Privacy](https://shaba.sh/privacy/) · [Support](https://github.com/shabash-dev/shabash-plugins/issues)

In Claude Code, add the cloud marketplace and install the plugin.

```
/plugin marketplace add shabash-dev/shabash-plugins#cloud-board
/plugin install shabash@shabash-board
```

In Codex, download this branch and add the extracted folder as a marketplace. From that folder run

```
codex plugin marketplace add .
codex plugin add shabash@shabash-board
```

Use the cloud edition or the local edition in a session. Both provide the same overview skill.
