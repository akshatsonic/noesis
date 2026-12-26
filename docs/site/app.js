const readme = 'https://github.com/akshatsonic/noesis/blob/ca415d955d6082517758641fc4ce9783535d5db2/README.md';
const examples = new Map([
  ['which services run in the local setup?', {
    answer: 'The local Compose setup runs the Noesis portal, Memgraph, and Ollama.',
    evidence: '“This Compose setup runs the portal, Memgraph, and Ollama on one computer.”',
    href: `${readme}#L24`,
    linkText: 'Open README line 24 ↗',
  }],
  ['how do i start the local stack?', {
    answer: 'Build and start the services with docker compose up --build -d.',
    evidence: '“Build and start the services:” followed by “docker compose up --build -d”',
    href: `${readme}#L41-L44`,
    linkText: 'Open README lines 41–44 ↗',
  }],
]);
const form = document.querySelector('#question-form');
const input = document.querySelector('#question');
const answer = document.querySelector('#answer-text');
const evidence = document.querySelector('#answer-evidence');
const link = document.querySelector('#answer-link');
function showExample(question) {
  input.value = question;
  const normalized = question.trim().toLowerCase().replace(/\s+/g, ' ');
  const result = examples.get(normalized) || { answer: 'No scripted answer for this question.', evidence: 'Try one of the two documentation questions.' };
  answer.textContent = result.answer;
  evidence.textContent = result.evidence;
  link.hidden = !result.href;
  if (result.href) {
    link.href = result.href;
    link.textContent = result.linkText;
  }
}
form.addEventListener('submit', (event) => { event.preventDefault(); showExample(input.value); });
document.querySelectorAll('[data-query]').forEach((button) => button.addEventListener('click', () => showExample(button.dataset.query)));
