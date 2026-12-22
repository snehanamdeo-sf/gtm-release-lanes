# 0004. Lane taxonomy by runtime impact

| | |
|---|---|
| Status | **Open question, not designed** |
| Decision owner | Sneha |
| Related | [index](README.md), [0001 Review case log](0001-review-case-log.md), [earned autonomy](../../release-pipeline/ledger/EARNED_AUTONOMY.md), `release-pipeline/policy/` |

**In one sentence:** the strict lanes may need finer buckets based on whether a change runs at all
once deployed, and teams may need a way to choose what counts as strict for them.

## The question

Today a change's lane comes from what it is (a trigger, a validation rule, a flow) and which object it
touches. Two changes of the same type can differ a lot in runtime impact:

- An **inactive** validation rule, or an inactive trigger or trigger-handler record, changes nothing
  when deployed. It only matters when someone activates it.
- An **active** trigger runs on the next record edit and can change data at once.

Two ideas to explore:

1. **Finer buckets under the strict lanes,** keyed on runtime impact, so a change that does nothing
   until activated does not wait in the same queue as one that rewrites quotes.
2. **A team-editable strictness document** where each team says which change types count as strict
   and need a person in the loop, instead of editing the catalog YAML.

## Questions to answer before designing

1. Is "inactive" trustworthy at deploy time? An inactive rule can be activated later by a person or a
   later release; that activation would itself need a lane.
2. Which Salesforce metadata exposes active/inactive in source (validation rules `active`, flows
   `status`, trigger frameworks that toggle handlers through custom metadata)?
3. Does a team-editable document sit under `policy/` (strictest lane to change) or somewhere teams
   can edit with less ceremony? Should loosening and tightening be equally easy to change?
4. Could a finer bucket loosen a lane for a change that is strict today, and what evidence would
   that need ([0001](0001-review-case-log.md#rules-for-using-them) allows only outcomes to argue for
   loosening)?
5. How do new buckets map onto earned autonomy's change classes and the case log's grouping?

No answers are proposed here.
