-- Schema v7: a run may not review the spec it wrote, through an UPDATE either
-- (R6.5). Migration 0006 checks only INSERT INTO reviews; these triggers refuse
-- an UPDATE that makes a review's run the same as its spec's run, from either
-- side: changing the review's run or spec, or changing the spec's run.
CREATE TRIGGER reviews_not_by_the_author_on_update
BEFORE UPDATE OF run_id, spec_id ON reviews
WHEN NEW.run_id = (SELECT run_id FROM specs WHERE id = NEW.spec_id)
BEGIN
   SELECT RAISE(ABORT, 'a run may not review the spec it wrote');
END;
CREATE TRIGGER specs_not_reviewed_by_the_author_on_update
BEFORE UPDATE OF run_id ON specs
WHEN EXISTS (SELECT 1 FROM reviews WHERE spec_id = NEW.id AND run_id = NEW.run_id)
BEGIN
   SELECT RAISE(ABORT, 'a run may not review the spec it wrote');
END;
