// Starts the daily digest at a set time from Google Apps Script. Setup: deploy/README.md, "An exact delivery time".
const TIMES = [[7, 45], [9, 15], [12, 0]];   // UK time; the later two only matter if an earlier run failed

function fire() {
  const p = PropertiesService.getScriptProperties();
  const url = 'https://api.github.com/repos/' + p.getProperty('REPO') +
    '/actions/workflows/daily-digest.yml/dispatches';
  UrlFetchApp.fetch(url, {   // throws on an error reply, and Google then emails the owner
    method: 'post',
    contentType: 'application/json',
    headers: {Authorization: 'Bearer ' + p.getProperty('GH_TOKEN'), Accept: 'application/vnd.github+json'},
    payload: JSON.stringify({ref: 'main', inputs: {only_if_due: 'true'}}),
  });
}

function setup() {
  ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t));
  TIMES.forEach(([h, m]) => ScriptApp.newTrigger('fire').timeBased()
    .everyDays(1).atHour(h).nearMinute(m).inTimezone('Europe/London').create());
}
