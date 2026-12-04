/** Every UI string (PT-BR). Keys are stable; a second locale is another file with this shape. */
export const t = {
  app: { name: "BABELITH", mainNav: "Principal" },
  nav: { dashboard: "Painel", library: "Biblioteca", newJob: "Novo job", queue: "Fila" },
  session: {
    expired: "Sessão expirada. Feche esta aba e abra o BABELITH pelo atalho.",
    why: "O servidor foi reiniciado ou a sessão não vale mais. O atalho cria uma sessão nova.",
  },
  worker: {
    label: "Worker",
    status: {
      stopped: "Parado",
      starting: "Iniciando",
      running: "Rodando",
      stopping: "Parando",
      external: "Rodando no terminal",
    } as Record<string, string>,
    start: "Iniciar worker",
    stop: "Parar worker",
    stopHint: "Termina a tarefa atual e para. Pode levar alguns minutos.",
    external: "Um worker iniciado fora da UI está em execução. Controle-o pelo terminal.",
    exitCode: (code: number) => `Saiu com código ${code}.`,
    suspended: (reason: string) => `Suspenso: ${reason}`,
    pid: (pid: number) => `pid ${pid}`,
    unknown: "Estado desconhecido",
  },
  job: {
    state: {
      queued: "Na fila",
      running: "Processando",
      pausing: "Pausando",
      paused: "Pausado",
      cancelling: "Cancelando",
      cancelled: "Cancelado",
      failed: "Falhou",
      needs_review: "Precisa de revisão",
      completed: "Concluído",
      completed_with_warnings: "Concluído com avisos",
    } as Record<string, string>,
  },
  progress: {
    tasks: (done: number, total: number) => `${done} de ${total} tarefas`,
    unknown: "calculando etapas",
    method:
      "Progresso = tarefas concluídas ÷ total de tarefas do job, sem ponderação por duração. Sem tempo estimado.",
  },
  error: {
    title: "Algo deu errado",
    retry: "Tentar de novo",
    request: (id: string) => `pedido ${id}`,
    network: "Sem resposta do servidor do BABELITH. Ele ainda está aberto?",
    dbBusy: "O banco está ocupado pelo worker. Tente de novo em alguns segundos.",
  },
  common: { loading: "Carregando…", close: "Fechar" },
} as const;
