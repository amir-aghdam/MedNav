/** A surgeon's committed answer: the value sent to the executor, its label, the question, and when it was given. */
export interface CommittedAnswer {
  value: string;
  label: string;
  question: string;
  /** ISO time the answer was committed. */
  at: string;
}
