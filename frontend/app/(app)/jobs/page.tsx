"use client";

import { useEffect, useState } from "react";
import { motion, useReducedMotion } from "motion/react";

import RequireSignIn from "@/components/session/RequireSignIn";
import JobCard from "@/components/app/JobCard";
import { fetchJobs, type JobMatch } from "@/lib/api/jobs";
import { ease } from "@/lib/motion";

const cardStaggerVariants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.06 } },
};

export default function JobsPage() {
  return (
    <RequireSignIn what="your job matches">
      <JobsContent />
    </RequireSignIn>
  );
}

function JobsContent() {
  const reduced = useReducedMotion() ?? false;
  const cardFadeUpVariants = {
    hidden: reduced ? { opacity: 0 } : { opacity: 0, y: 8 },
    visible: {
      opacity: 1,
      y: 0,
      transition: { duration: 0.25, ease: ease.out },
    },
  };
  const [jobs, setJobs] = useState<JobMatch[] | null>(null);

  useEffect(() => {
    fetchJobs()
      .then(setJobs)
      .catch(() => setJobs([]));
  }, []);

  return (
    <div>
      <header>
        <h1 className="text-h3">Your top job matches</h1>
        <p className="mt-2 max-w-[640px] text-[14px] text-text-muted">
          We&apos;ve ranked recent postings by overlap with your skill profile.
          Red chips show the gap you&apos;d need to fill for each role.
        </p>
      </header>

      <motion.div
        initial="hidden"
        animate="visible"
        variants={cardStaggerVariants}
        className="mt-8 space-y-4"
      >
        {(jobs ?? []).map((job) => (
          <motion.div key={job.id} variants={cardFadeUpVariants}>
            <JobCard job={job} />
          </motion.div>
        ))}
      </motion.div>
    </div>
  );
}
