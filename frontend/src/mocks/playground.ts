// Synthetic playground responses; no resume or job board is contacted.
import { http, HttpResponse, delay } from 'msw'

const latency = (total_seconds: number, phases: [string, number, number][]) => ({
  total_seconds,
  phases: phases.map(([name, calls, seconds]) => ({ name, calls, seconds })),
})

export const playgroundHandlers = [
  http.post('/api/playground/upload', async ({ request }) => {
    const form = await request.formData()
    const chosen = String(form.get('model') || '')
    const model =
      form.get('pipeline') === 'fast'
        ? `fast pipeline: 3 sections with ${chosen || 'gpt-4o-mini'}`
        : chosen || 'gpt-6.1-sol'
    return HttpResponse.json({
      profile: {
        name: 'Alex Example',
        headline: 'Data Analyst',
        profile: 'Early-career analyst.',
        career_level: 'junior',
        years_of_experience: 1.5,
        work_history: ['Data Analyst | Example Co | March 2024 – Present'],
        education: ['Bachelor of Computing | Example University | 2023'],
        tech_skills: ['Python', 'SQL', 'Kubernetes'],
        soft_skills: [],
        experience_evidence: [],
        preferred_domains: ['Junior Data Analyst'],
        target_roles_reason: 'Python and SQL work at a junior level.',
        section_headings: ['Experience', 'Education', 'Projects', 'Certifications'],
        sections: [{ heading: 'Projects', entries: ['Job tracker | Personal | Python'] }],
        source_text: 'Synthetic resume text',
      },
      check: {
        source_text_available: true,
        missing_fields: [],
        empty_sections: ['Certifications'],
        entries_checked: 3,
        unsupported_entries: [],
        skills_not_in_resume: ['Kubernetes'],
        years_check: '',
      },
      model,
      structured:
        form.get('pipeline') === 'structured'
          ? { candidate_id: null, name: 'Alex Example', filters: { career_level: 'junior', relevant_domain_years: 1.5 } }
          : null,
      latency: latency(4.2, [
        ['resume.extract_text', 1, 0.3],
        ['resume.extract_profile', 1, 3.8],
      ]),
    })
  }),
  http.get('/api/playground/ingestion/progress', () =>
    HttpResponse.json({
      running: true,
      status: 'Collection round 2/30: seek — collecting another batch.',
      jobs: 4,
    }),
  ),
  // Long enough for the progress bar to poll once, as a live collection would.
  http.post('/api/playground/ingestion', async () => {
    await delay(1500)
    return HttpResponse.json({
      status: 'Adaptive collection finished: 1 eligible postings; 2/12 search batches',
      messages: [],
      collected: { linkedin: 3 },
      counts: [{ stage: 'filter', reason: 'posted too long ago', board: 'linkedin', count: 2 }],
      jobs: [
        {
          title: 'Junior Data Analyst',
          company: 'Example Co',
          location: 'Sydney NSW',
          board: 'linkedin',
          posted_at: '2026-11-01',
          url: 'https://example.test/job',
          description_chars: 1800,
          description: 'Synthetic posting: Python and SQL reporting.',
        },
      ],
      records: [
        {
          text: 'Junior Data Analyst\nPython and SQL reporting.',
          tokens: 9,
          metadata: {
            title: 'Junior Data Analyst',
            company: 'Example Co',
            source: 'linkedin',
            url: 'https://example.test/job',
            embedding_text_version: 'focused-v1',
            pre_screen_note: '',
            seniority_level: 'junior',
            min_years_exp: -1,
            city: 'sydney',
            country: 'australia',
            work_arrangement: 'unknown',
            posted_at_ts: 1793491200,
          },
        },
      ],
      dropped: [
        {
          title: 'Old Analyst Role',
          company: 'Old Co',
          location: 'Sydney NSW',
          board: 'linkedin',
          stage: 'filter',
          reason: 'posted too long ago',
          url: 'https://example.test/old',
        },
      ],
      latency: latency(41.5, [
        ['jobs.batch.linkedin', 2, 12.4],
        ['jobs.filter_cards', 2, 0.01],
        ['jobs.select_descriptions', 1, 0.02],
        ['jobs.filter_descriptions', 2, 26.9],
      ]),
    })
  }),
  http.post('/api/playground/pre-filter', () =>
    HttpResponse.json({
      user: {
        places: [{ city: 'sydney', country: 'australia' }],
        work_arrangement: 'unknown',
        posted_after_ts: null,
        years_exp: 1,
        target_seniority: 'junior',
      },
      where: { $and: [{ city: { $in: ['sydney', ''] } }, { country: { $in: ['australia', ''] } }] },
      results: [{ index: 0, kept: true, reasons: [] }],
    }),
  ),
  http.post('/api/playground/queries', () =>
    HttpResponse.json({
      queries: [
        { text: 'Job ad: Graduate Data Analyst, 0-1 years. Python and SQL reporting.', weight: 1 / 3 },
        { text: 'Data analysis: Python, SQL, Excel', weight: 1 / 3 },
        { text: 'Keywords: Python SQL Excel', weight: 1 / 3 },
      ],
      latency: latency(0.8, [['query_architect', 1, 0.7]]),
    }),
  ),
  http.post('/api/playground/retrieval', () =>
    HttpResponse.json({
      queries: [
        { text: 'Junior Data Analyst', weight: 1 },
        { text: 'Python SQL', weight: 1 },
      ],
      ranked: [
        {
          rank: 1,
          title: 'Junior Data Analyst',
          company: 'Example Co',
          location: 'Sydney NSW',
          board: 'linkedin',
          url: 'https://example.test/job',
          score: 0.0164,
        },
      ],
      total_jobs: 1,
      latency: latency(3.1, [['jobs.retrieve', 1, 2.9]]),
    }),
  ),
  http.post('/api/playground/post-retrieval', () =>
    HttpResponse.json({
      ranked: [
        {
          rank: 1,
          final_rank: 1,
          retrieval_rank: 1,
          rank_delta: 0,
          title: 'Junior Data Analyst',
          company: 'Example Co',
          location: 'Sydney NSW',
          board: 'linkedin',
          url: 'https://example.test/job',
          score: 0.0164,
          seniority_level: 'junior',
          min_years_exp: -1,
          rerank_score: 0.8,
          level_multiplier: 1,
          years_multiplier: 1,
          seniority_multiplier: 1,
          years_sentences: ['2+ years of Python for reporting.'],
          skill_matches: [{ skill: 'python', required: 2, kind: 'dated', years: 3 }],
          skill_adjustment: 0.1,
          final_score: 0.9,
        },
      ],
      reranked: true,
      pool_size: 1,
      total_jobs: 1,
      unique_jobs: 1,
      skill_years_jobs: 1,
      latency: latency(0.4, [['jobs.rerank', 1, 0.4]]),
    }),
  ),
  http.post('/api/playground/generation', () =>
    HttpResponse.json({
      models: [
        { provider: 'claude', model_id: 'claude-test', seconds: 4.2, evaluated: 1, failed: 0 },
        { provider: 'ollama', model_id: 'ollama-test', seconds: 0.1, evaluated: 0, failed: 1 },
      ],
      jobs: [
        {
          rank: 1,
          title: 'Junior Data Analyst',
          company: 'Example Co',
          location: 'Sydney NSW',
          url: 'https://example.test/job',
          assessments: {
            claude: {
              fit_category: 'strong_match',
              rationale: 'Synthetic rationale for the role.',
              mismatch_reason: '',
              experience_alignment: 'meets',
              missing_skills: [],
              error: '',
            },
            ollama: { fit_category: null, rationale: '', mismatch_reason: '',
              experience_alignment: '', missing_skills: [], error: 'network: connection refused' },
          },
        },
      ],
      latency: latency(4.3, [['evaluation.provider', 2, 4.2]]),
    }),
  ),
]
