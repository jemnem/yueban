ALTER TABLE public.lessons ADD COLUMN IF NOT EXISTS dynasty VARCHAR(16) NOT NULL DEFAULT '';
COMMENT ON COLUMN public.lessons.dynasty IS '门户朝代归类枚举（app/dynasty.py），空=未人工归类，非空时优先于关键词兜底';
