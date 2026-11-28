// GET /api/runs -> latest workflow runs (both workflows)
const { REPO, json, guard, gh } = require("../lib/github");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    const d = await gh(`/repos/${REPO}/actions/runs?per_page=12`);
    const runs = (d.workflow_runs || []).map((r) => ({
      name: r.name, event: r.event, status: r.status, conclusion: r.conclusion,
      created_at: r.created_at, url: r.html_url, run_number: r.run_number,
    }));
    return json(200, { runs });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
