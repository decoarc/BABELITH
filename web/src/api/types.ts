import type { components } from "./schema";

type S = components["schemas"];
export type Worker = S["WorkerOut"];
export type Summary = S["SummaryOut"];
export type JobItem = S["JobItem"];
export type Job = S["JobOut"];
export type Stage = S["StageOut"];
export type Progress = S["Progress"];
export type Operation = S["OperationOut"];
