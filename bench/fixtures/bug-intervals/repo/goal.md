Bug report: merge([[1, 3], [3, 5]]) returns [[1, 3], [3, 5]]. Intervals that touch at an endpoint should be merged
into one: [[1, 5]].
