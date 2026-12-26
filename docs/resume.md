# Putting this on your CV

Change something first (see [Now make it yours](guide.md#now-make-it-yours)). Interviewers ask
what **you** did.

## Example bullets

> Built an agent that monitors hourly sales data, finds the exact region, product and channel behind an
> anomaly, and explains the cause from the change log.

> Wrote the anomaly detector with a scan statistic over 210 slices and 5 metrics. It found __ of __
> planted incidents with __ false alarms in 41 quiet days.

> Made it holiday-aware by learning each holiday's effect from last year, which removed __ extra alerts.

Fill the blanks from **your own** eval run. An interviewer will ask how you measured it.

## Questions to be ready for

- **Why not let the AI find the anomalies?** Checking 1,050 series every hour is arithmetic. Code does it
  for free and gives the same answer every time. The AI does the part that needs reading.
- **Why not an alert on each metric?** You would get 30 alerts for one problem. Here, one problem is one
  incident, at the slice where it lives.
- **How do you choose the slice?** The one whose numbers are most surprising. Too wide adds normal data
  and too narrow leaves evidence out, so both score lower.
- **How do you avoid false alarms when you test so many slices?** A high minimum score, a minimum effect,
  two hours in a row, and a count of false alarms on weeks where nothing happened.
- **How do you handle Christmas?** Leave holidays out of the baseline, and expect what the same holiday
  did last year.
- **Correlation or causation?** Correlation. It shows a change that came first, could reach that slice,
  and fits the metric. Proof needs a rollback or an experiment.
- **What if the tracking breaks?** Compare metrics. Visits down with orders unchanged is a counting
  problem.
- **What changes in production?** Late data, an owner for the change log, and feedback on which alerts
  were useful.
