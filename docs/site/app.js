const examples = new Map([
  ['what does atlas depend on?', { answer: 'Atlas depends on Search.', evidence: '“Atlas depends on Search.”', link: true }],
  ['how many apis does atlas have?', { answer: 'This example has no supported API count.', evidence: 'The sample sentence names a dependency, not an API count.', link: false }],
]);
const form = document.querySelector('#question-form');
const input = document.querySelector('#question');
const answer = document.querySelector('#answer-text');
const evidence = document.querySelector('#answer-evidence');
const link = document.querySelector('#answer-link');
function showExample(question) {
  input.value = question;
  const normalized = question.trim().toLowerCase().replace(/\s+/g, ' ');
  const result = examples.get(normalized) || { answer: 'No scripted answer for this question.', evidence: 'Try one of the two example questions.', link: false };
  answer.textContent = result.answer;
  evidence.textContent = result.evidence;
  link.hidden = !result.link;
}
form.addEventListener('submit', (event) => { event.preventDefault(); showExample(input.value); });
document.querySelectorAll('[data-query]').forEach((button) => button.addEventListener('click', () => showExample(button.dataset.query)));
