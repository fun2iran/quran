PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS surahs (
  surah_no INTEGER PRIMARY KEY,
  name_ar TEXT,
  name_fa TEXT,
  ayah_count INTEGER
);
CREATE TABLE IF NOT EXISTS verses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  surah_no INTEGER NOT NULL,
  ayah_no INTEGER NOT NULL,
  text_uthmani TEXT NOT NULL,
  source_id TEXT NOT NULL,
  UNIQUE(surah_no, ayah_no),
  FOREIGN KEY(surah_no) REFERENCES surahs(surah_no)
);
CREATE TABLE IF NOT EXISTS word_occurrences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  surah_no INTEGER NOT NULL,
  ayah_no INTEGER NOT NULL,
  position INTEGER NOT NULL,
  surface_uthmani TEXT NOT NULL,
  normalized_search TEXT,
  verse_id INTEGER,
  UNIQUE(surah_no, ayah_no, position),
  FOREIGN KEY(verse_id) REFERENCES verses(id)
);
CREATE INDEX IF NOT EXISTS idx_word_surface ON word_occurrences(surface_uthmani);
CREATE INDEX IF NOT EXISTS idx_word_norm ON word_occurrences(normalized_search);
CREATE TABLE IF NOT EXISTS morphology_segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  surah_no INTEGER NOT NULL,
  ayah_no INTEGER NOT NULL,
  word_no INTEGER NOT NULL,
  segment_no INTEGER NOT NULL,
  segment_form TEXT NOT NULL,
  tag TEXT,
  features TEXT,
  source_id TEXT NOT NULL,
  UNIQUE(surah_no, ayah_no, word_no, segment_no, source_id)
);
CREATE TABLE IF NOT EXISTS lexical_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lemma TEXT,
  root_ar TEXT,
  pos TEXT,
  root_meaning_fa TEXT,
  word_meaning_fa TEXT,
  context_meaning_fa TEXT,
  source_id TEXT,
  confidence TEXT DEFAULT 'unreviewed'
);
CREATE TABLE IF NOT EXISTS analysis_claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  occurrence_id INTEGER,
  claim_type TEXT NOT NULL,
  claim_value TEXT NOT NULL,
  source_id TEXT NOT NULL,
  status TEXT DEFAULT 'unreviewed',
  notes TEXT,
  FOREIGN KEY(occurrence_id) REFERENCES word_occurrences(id)
);
CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  version TEXT,
  url TEXT,
  license TEXT,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS verse_translations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  surah_no INTEGER NOT NULL,
  ayah_no INTEGER NOT NULL,
  language TEXT NOT NULL,
  edition_id TEXT NOT NULL,
  translation_text TEXT NOT NULL,
  source_id TEXT NOT NULL,
  UNIQUE(surah_no, ayah_no, edition_id)
);
CREATE INDEX IF NOT EXISTS idx_translation_verse ON verse_translations(surah_no, ayah_no);


CREATE TABLE IF NOT EXISTS morphology_analyses (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 surah_no INTEGER NOT NULL,
 ayah_no INTEGER NOT NULL,
 word_no INTEGER NOT NULL,
 surface_form TEXT NOT NULL,
 lemma TEXT,
 root_ar TEXT,
 pattern TEXT,
 part_of_speech TEXT,
 morphology_json TEXT,
 source_id TEXT NOT NULL,
 confidence TEXT DEFAULT 'unreviewed',
 notes TEXT,
 UNIQUE(surah_no,ayah_no,word_no,source_id)
);
CREATE INDEX IF NOT EXISTS idx_morphology_location
 ON morphology_analyses(surah_no,ayah_no,word_no);
CREATE TABLE IF NOT EXISTS syntax_analyses (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 surah_no INTEGER NOT NULL,
 ayah_no INTEGER NOT NULL,
 word_no INTEGER NOT NULL,
 syntactic_role TEXT,
 case_mark TEXT,
 grammatical_state TEXT,
 governor_word_no INTEGER,
 relation TEXT,
 source_id TEXT NOT NULL,
 confidence TEXT DEFAULT 'unreviewed',
 notes TEXT,
 UNIQUE(surah_no,ayah_no,word_no,source_id)
);
CREATE INDEX IF NOT EXISTS idx_syntax_location
 ON syntax_analyses(surah_no,ayah_no,word_no);
