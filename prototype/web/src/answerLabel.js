const labels = { general: '通用知识', textbook: '教材答疑', clarify: '补充题干', greeting: '问候' }

export function answerLabel(message) {
  const provider = message.mode === 'openai_compatible' ? '硅基流动' : '模拟回答'
  return [provider, labels[message.answer_kind]].filter(Boolean).join(' · ')
}
