import type { Clarification } from './types.ts'

export const clarifications: Clarification[] = [
  {
    query: 'машина',
    prompt: 'Уточните, что вы ищете',
    options: [
      { id: 'car', label: 'Автомобиль', serviceId: 'order-car' },
      { id: 'vm', label: 'Виртуальная машина', serviceId: 'access-vm' },
    ],
  },
  {
    query: 'кулер',
    prompt: 'Уточните, что вы ищете',
    options: [
      { id: 'water', label: 'Вода', serviceId: 'order-water' },
      { id: 'fan', label: 'Вентилятор компьютера', serviceId: 'broken-hardware' },
    ],
  },
]

export const typoFixes: Record<string, string> = {
  прнтер: 'принтер',
  катридж: 'картридж',
  вайфай: 'wifi',
}

export const emptyQueryExamples = ['квантовый принтер на луне', 'zzzz']
