# Cluster summary for the OOD dashboard home page.
# Read-only Slurm CLI queries; no cluster state is changed.
require 'open3'
require 'time'
require 'json'

module ClusterSummaryHelper
  # Slurm allocation view: RealMemory/AllocMem, not Linux MemFree/MemAvailable.
  # The OOD dashboard must show what Slurm will actually schedule, otherwise
  # page cache is misreported as unavailable memory.
  def slurm_node_allocations
    details = {}
    out, status = Open3.capture2('scontrol', 'show', 'node', '-o')
    return details unless status.success?

    out.each_line do |line|
      name = line[/\bNodeName=([^\s]+)/, 1]
      next if name.blank?

      real = line[/\bRealMemory=(\d+)/, 1].to_i
      alloc = line[/\bAllocMem=(\d+)/, 1].to_i
      details[name] = { real_memory: real, alloc_memory: alloc }
    end
    details
  rescue StandardError => e
    Rails.logger.warn("slurm_node_allocations failed: #{e.class}: #{e.message}")
    {}
  end

  # Parse squeue %m values such as 100G / 300G / N/A into MB.
  def slurm_memory_mb(value)
    text = value.to_s.strip.sub(/[nc]\z/i, '')
    return 0 if text.empty? || text =~ /\A(?:N\/A|0)\z/i

    if text =~ /\A([\d.]+)\s*([KMGT])\z/i
      amount = Regexp.last_match(1).to_f
      case Regexp.last_match(2).upcase
      when 'K' then (amount / 1024.0).round
      when 'M' then amount.round
      when 'G' then (amount * 1024).round
      when 'T' then (amount * 1024 * 1024).round
      end
    else
      text.to_i
    end
  end

  def cluster_summary
    return @cluster_summary if defined?(@cluster_summary) && @cluster_summary

    nodes = []
    alloc_details = slurm_node_allocations
    out, status = Open3.capture2('sinfo', '-a', '-N', '-h', '-o', '%N|%P|%t|%c|%m|%e|%C|%O')
    if status.success?
      out.each_line do |line|
        name, partitions, state, cpus, memory_mb, free_memory_mb, cpu_state, load = line.strip.split('|')
        next if name.blank?

        _alloc, idle, _other, _total = cpu_state.to_s.split('/').map(&:to_i)
        node_partitions = partitions.to_s.split(',').map { |p| p.sub(/\*\z/, '') }
        total_cpus = cpus.to_i
        total_mem = memory_mb.to_i
        avail_cpus = [idle.to_i, total_cpus].min
        node_name = name.sub(/\*\z/, '')
        detail = alloc_details[node_name]
        if detail && detail[:real_memory].to_i > 0
          total_mem = detail[:real_memory].to_i
          avail_mem = [total_mem - detail[:alloc_memory].to_i, 0].max
        else
          # Fallback only when scontrol did not provide the node.
          avail_mem = [free_memory_mb.to_i, total_mem].min
        end
        nodes << {
          name: name.sub(/\*\z/, ''),
          partitions: node_partitions,
          restricted: (node_partitions & restricted_partition_names).any?,
          state: state.to_s,
          cpus: total_cpus,
          memory_mb: total_mem,
          available_memory_mb: avail_mem,
          available_cpus: avail_cpus,
          load: load.to_f,
          cpu_used_percent: total_cpus > 0 ? [[(total_cpus - avail_cpus).to_f / total_cpus * 100.0, 0.0].max, 100.0].min : 0.0,
          memory_used_percent: total_mem > 0 ? [[(total_mem - avail_mem).to_f / total_mem * 100.0, 0.0].max, 100.0].min : 0.0,
          memory_source: detail ? 'slurm_allocation' : 'free_mem_fallback',
          current_users: 0,
          current_jobs: 0,
          historical_jobs: 0
        }
      end
    end
    nodes = nodes.uniq { |n| n[:name] }

    # Current queue state (all users), including pending jobs.
    jobs = []
    jout, jstatus = Open3.capture2('squeue', '-a', '-h', '-P', '-o', '%i|%u|%T|%C|%m|%N|%j')
    if jstatus.success?
      jout.each_line do |line|
        job_id, user, state, cpus, memory, node_list, name = line.strip.split('|', 7)
        next if user.blank?

        jobs << {
          job_id: job_id.to_s,
          user: user.to_s,
          state: state.to_s,
          cpus: cpus.to_i,
          memory_mb: slurm_memory_mb(memory),
          nodes: expand_node_list(node_list),
          name: name.to_s.strip
        }
      end
    end
    # squeue -a can duplicate a job when it spans multiple partitions; keep one row per JobID.
    jobs = jobs.uniq { |j| j[:job_id] }
    current_jobs = jobs.sort_by { |j| [j[:state] == 'PENDING' ? 0 : 1, j[:job_id].to_i] }

    # Current users/jobs per node (running jobs only).
    by_node = nodes.each_with_object({}) { |n, h| h[n[:name]] = n }
    jobs.select { |j| j[:state] == 'RUNNING' }.each do |job|
      job[:nodes].each do |node_name|
        node = by_node[node_name]
        next unless node

        node[:current_jobs] += 1
        node[:users] ||= []
        node[:users] << job[:user]
      end
    end
    nodes.each do |n|
      n[:current_users] = (n.delete(:users) || []).uniq.size
    end

    # Historical jobs per node + period/top-user stats from Slurm accounting (cache 5 min).
    history = historical_stats
    nodes.each { |n| n[:historical_jobs] = history[:node_counts].fetch(n[:name], 0) }

    total_cpus = nodes.sum { |n| n[:cpus] }
    total_mem = nodes.sum { |n| n[:memory_mb] }
    avail_cpus = nodes.sum { |n| n[:available_cpus] }
    avail_mem = nodes.sum { |n| n[:available_memory_mb] }
    load_series = cluster_load_series(nodes, total_cpus, total_mem)
    node_load_series = cluster_node_load_series(nodes)
    # Top users by current queued jobs (running + pending).
    top_users = jobs.group_by { |j| j[:user] }.map do |user, user_jobs|
      {
        user: user,
        jobs: user_jobs.size,
        cpus: user_jobs.sum { |j| j[:cpus].to_i },
        memory_mb: user_jobs.sum { |j| j[:memory_mb].to_i }
      }
    end.sort_by { |u| [-u[:jobs], -u[:cpus], u[:user]] }.first(5)

    @cluster_summary = {
      nodes: nodes,
      node_count: nodes.size,
      cpu_count: total_cpus,
      memory_mb: total_mem,
      available_cpus: avail_cpus,
      available_memory_mb: avail_mem,
      cpu_used_percent: total_cpus > 0 ? [[(total_cpus - avail_cpus).to_f / total_cpus * 100.0, 0.0].max, 100.0].min : 0.0,
      memory_used_percent: total_mem > 0 ? [[(total_mem - avail_mem).to_f / total_mem * 100.0, 0.0].max, 100.0].min : 0.0,
      average_load: nodes.empty? ? 0.0 : (nodes.sum { |n| n[:load] }.to_f / nodes.size),
      users: jobs.map { |j| j[:user] }.uniq.size,
      job_count: jobs.size,
      running_jobs: jobs.count { |j| j[:state] == 'RUNNING' },
      pending_jobs: jobs.count { |j| j[:state] == 'PENDING' },
      idle_nodes: nodes.count { |n| n[:state].downcase.include?('idle') },
      allocated_nodes: nodes.count { |n| n[:state].downcase.match?(/alloc|mix/) },
      historical_job_count: history[:total],
      today_jobs: history[:today],
      week_jobs: history[:week],
      month_jobs: history[:month],
      top_users: top_users,
      current_jobs: current_jobs,
      load_series: load_series,
      node_load_series: node_load_series,
      generated_at: Time.now
    }
  rescue StandardError => e
    Rails.logger.warn("cluster_summary failed: #{e.class}: #{e.message}")
    @cluster_summary = {
      nodes: [], node_count: 0, cpu_count: 0, memory_mb: 0, available_cpus: 0,
      available_memory_mb: 0, cpu_used_percent: 0.0, memory_used_percent: 0.0,
      average_load: 0.0, users: 0, job_count: 0, running_jobs: 0, pending_jobs: 0,
      idle_nodes: 0, allocated_nodes: 0, historical_job_count: 0,
      today_jobs: 0, week_jobs: 0, month_jobs: 0, top_users: [], current_jobs: [], load_series: [], node_load_series: [],
      generated_at: Time.now, error: e.message
    }
  end

  # Color for availability columns: >= half green, < half yellow, zero red.
  def cluster_availability_class(available, total)
    return 'text-danger' if available.to_i <= 0
    return 'text-warning' if total.to_i > 0 && available.to_f < total.to_f / 2.0

    'text-success'
  end
  # Color for node utilization columns: low green, medium yellow, high red.
  def cluster_usage_class(percent)
    value = percent.to_f
    return 'text-danger' if value >= 80.0
    return 'text-warning' if value >= 50.0

    'text-success'
  end

  # Load average is shown relative to the node CPU count:
  # < 50% green, 50-80% yellow, >= 80% red.
  def cluster_load_class(load, cpus)
    ratio = cpus.to_i > 0 ? load.to_f / cpus.to_f : 0.0
    return 'text-danger' if ratio >= 0.8
    return 'text-warning' if ratio >= 0.5

    'text-success'
  end


  # Inline SVG line chart for the last-24h Slurm allocated load.
  def cluster_load_chart_svg(series)
    return ''.html_safe if series.empty?

    width = 1000
    height = 200
    left = 62
    right = 22
    top = 20
    bottom = 34
    plot_w = width - left - right
    plot_h = height - top - bottom
    n = series.length
    x = ->(i) { left + (n <= 1 ? 0 : plot_w * i.to_f / (n - 1)) }
    y = ->(pct) { top + plot_h * (1.0 - [[pct.to_f, 0.0].max, 100.0].min / 100.0) }
    cpu_points = series.each_with_index.map { |p, i| "#{x.call(i).round(1)},#{y.call(p[:cpu_pct]).round(1)}" }.join(' ')
    mem_points = series.each_with_index.map { |p, i| "#{x.call(i).round(1)},#{y.call(p[:mem_pct]).round(1)}" }.join(' ')
    grid = ''
    [0, 25, 50, 75, 100].each do |pct|
      yy = y.call(pct)
      grid << %(<line x1="#{left}" y1="#{yy.round(1)}" x2="#{width - right}" y2="#{yy.round(1)}" stroke="#e5e7eb" stroke-width="1"/>)
      grid << %(<text x="#{left - 8}" y="#{(yy + 4).round(1)}" text-anchor="end" fill="#6b7280" font-size="11">#{pct}%</text>)
    end
    labels = ''
    series.each_with_index do |p, i|
      next unless (i % 6).zero? || i == n - 1

      xx = x.call(i)
      labels << %(<text x="#{xx.round(1)}" y="#{height - 10}" text-anchor="middle" fill="#6b7280" font-size="10">#{ERB::Util.html_escape(p[:label])}</text>)
    end
    <<~SVG.html_safe
      <svg viewBox="0 0 #{width} #{height}" width="100%" height="#{height}" role="img" aria-label="Slurm allocated CPU and memory over the last 24 hours">
        #{grid}
        <polyline points="#{cpu_points}" fill="none" stroke="#2563eb" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
        <polyline points="#{mem_points}" fill="none" stroke="#f59e0b" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
        #{labels}
      </svg>
    SVG
  end

  # Inline SVG chart for per-node load average (last 24h).
  def node_load_chart_svg(series)
    return ''.html_safe if series.empty?

    width = 1000
    height = 200
    left = 58
    right = 20
    top = 18
    bottom = 34
    plot_w = width - left - right
    plot_h = height - top - bottom
    all_points = series.flat_map { |s| s[:points] }
    return ''.html_safe if all_points.empty?

    times = all_points.map { |p| p[:time] }
    t_min = times.min
    t_max = times.max
    max_load = [all_points.map { |p| p[:load].to_f }.max || 0.0, 10.0].max
    y_max = (max_load * 1.10 / 10.0).ceil * 10.0
    x = ->(t) { t_max == t_min ? left + plot_w / 2.0 : left + plot_w * (t - t_min).to_f / (t_max - t_min).to_f }
    y = ->(v) { top + plot_h * (1.0 - [[v.to_f, 0.0].max, y_max].min / y_max) }
    grid = ''
    [0, 25, 50, 75, 100].each do |pct|
      val = y_max * pct / 100.0
      yy = y.call(val)
      grid << %(<line x1="#{left}" y1="#{yy.round(1)}" x2="#{width - right}" y2="#{yy.round(1)}" stroke="#e5e7eb" stroke-width="1"/>)
      grid << %(<text x="#{left - 8}" y="#{(yy + 4).round(1)}" text-anchor="end" fill="#6b7280" font-size="11">#{val.round(0).to_i}</text>)
    end
    labels = ''
    (0..4).each do |i|
      t = t_min + (t_max - t_min) * i / 4.0
      xx = x.call(t)
      label = t.getlocal('+08:00').strftime('%H:%M')
      labels << %(<text x="#{xx.round(1)}" y="#{height - 10}" text-anchor="middle" fill="#6b7280" font-size="10">#{label}</text>)
    end
    lines = ''
    series.each do |s|
      pts = s[:points]
      if pts.length >= 2
        path = pts.map { |p| "#{x.call(p[:time]).round(1)},#{y.call(p[:load]).round(1)}" }.join(' ')
        lines << %(<polyline points="#{path}" fill="none" stroke="#{s[:color]}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>)
      elsif pts.length == 1
        p = pts.first
        lines << %(<circle cx="#{x.call(p[:time]).round(1)}" cy="#{y.call(p[:load]).round(1)}" r="3" fill="#{s[:color]}"/>)
      end
    end
    <<~SVG.html_safe
      <svg viewBox="0 0 #{width} #{height}" width="100%" height="#{height}" role="img" aria-label="Per-node load average over the last 24 hours">
        #{grid}
        #{lines}
        #{labels}
      </svg>
    SVG
  end

  def cluster_memory_text(memory_mb)
    return '0G' if memory_mb.to_i <= 0

    gb = memory_mb.to_f / 1024.0
    text = if gb >= 100
             format('%.0fG', gb)
           else
             format('%.1fG', gb)
           end
    text.sub(/\.0G\z/, 'G')
  end

  def cluster_node_state_class(state, restricted = false)
    s = state.to_s.downcase
    return 'badge-warning' if restricted
    return 'badge-danger' if s.match?(/down|drain|fail|unk|alloc/)
    return 'badge-primary' if s.include?('mix')
    return 'badge-success' if s.include?('idle')

    'badge-secondary'
  end

  def cluster_node_state_text(state)
    case state.to_s.downcase
    when /idle/ then 'Available: no CPUs are currently allocated.'
    when /mix/ then 'Partially allocated: some CPUs are in use, some are available.'
    when /alloc/ then 'Fully allocated: all CPUs are in use; no free CPUs.'
    when /drain/ then 'Draining: no new jobs are accepted; existing jobs may still run.'
    when /down|fail/ then 'Unavailable: the node is down or failed.'
    when /comp/ then 'Completing: finishing current jobs.'
    when /unk/ then 'Unknown: the node state is not known yet.'
    else state.to_s
    end
  end

  # Partitions that are not open to every user (AllowGroups/AllowAccounts/AllowQos != ALL).
  def restricted_partition_names
    return @restricted_partition_names if defined?(@restricted_partition_names) && @restricted_partition_names

    names = []
    begin
      File.readlines('/etc/slurm/slurm.conf').each do |line|
        next unless line.start_with?('PartitionName=')

        name = line[/PartitionName=([^\s]+)/, 1]
        next if name.blank?

        restrictions = %w[AllowGroups AllowAccounts AllowQos].map { |key| line[/#{key}=([^\s]+)/, 1] }.compact
        names << name if restrictions.any? { |value| value != 'ALL' }
      end
    rescue StandardError
      out, status = Open3.capture2('scontrol', 'show', 'partition', '-o')
      if status.success?
        out.each_line do |line|
          name = line[/PartitionName=([^\s]+)/, 1]
          next if name.blank?

          restrictions = %w[AllowGroups AllowAccounts AllowQos].map { |key| line[/#{key}=([^\s]+)/, 1] }.compact
          names << name if restrictions.any? { |value| value != 'ALL' }
        end
      end
    end
    @restricted_partition_names = names.uniq
  end

  private

  def cluster_load_series(nodes, total_cpus, total_mem)
    Rails.cache.fetch('ood_cluster_load_series_v3', expires_in: 5.minutes) do
      now = Time.now
      start = now - 24 * 3600
      node_names = nodes.map { |n| n[:name] }
      jobs = []
      out, status = Open3.capture2(
        'sacct', '-a', '-X', '-S', start.strftime('%Y-%m-%dT%H:%M:%S'),
        '-E', now.strftime('%Y-%m-%dT%H:%M:%S'), '-P', '-o', 'Start,End,AllocCPUS,ReqMem,NodeList'
      )
      if status.success?
        out.each_line do |line|
          start_s, end_s, cpus, req_mem, node_list = line.strip.split('|')
          begin
            job_start = Time.parse(start_s)
            job_end = end_s.to_s =~ /Unknown/i ? now : Time.parse(end_s)
          rescue ArgumentError, TypeError
            next
          end
          job_nodes = expand_node_list(node_list)
          next if (job_nodes & node_names).empty?

          jobs << {
            start: job_start,
            end: job_end,
            cpus: cpus.to_i,
            memory_mb: slurm_memory_mb(req_mem)
          }
        end
      end

      (0..24).map do |i|
        t = start + i * 3600
        active = jobs.select { |j| j[:start] <= t && j[:end] >= t }
        cpu_sum = active.sum { |j| j[:cpus] }
        mem_sum = active.sum { |j| j[:memory_mb] }
        cpu_pct = total_cpus.positive? ? [[cpu_sum.to_f / total_cpus * 100.0, 0.0].max, 100.0].min : 0.0
        mem_pct = total_mem.positive? ? [[mem_sum.to_f / total_mem * 100.0, 0.0].max, 100.0].min : 0.0
        {
          time: t,
          label: t.getlocal('+08:00').strftime('%H:%M'),
          cpu_pct: cpu_pct.round(1),
          mem_pct: mem_pct.round(1)
        }
      end
    end
  end

  def cluster_node_load_series(nodes)
    path = '/var/www/ood/apps/sys/dashboard/tmp/ood-node-load/history.jsonl'
    return [] unless File.readable?(path)

    now = Time.now
    cutoff = now - 24 * 3600
    buckets = Hash.new { |h, k| h[k] = Hash.new { |hh, kk| hh[kk] = [] } }
    File.foreach(path) do |line|
      row = JSON.parse(line) rescue next
      begin
        t = Time.parse(row['time'])
      rescue ArgumentError, TypeError
        next
      end
      next if t < cutoff || t > now + 300
      node = row['node'].to_s
      load = row['load1'].to_f
      bucket = (t.to_i / 1800) * 1800
      buckets[node][bucket] << load
    end
    colors = %w[#2563eb #f59e0b #10b981 #8b5cf6 #ef4444 #14b8a6]
    nodes.each_with_index.map do |node, idx|
      points = buckets[node[:name]].sort.map do |ts, values|
        t = Time.at(ts).getlocal('+08:00')
        { time: t, label: t.strftime('%H:%M'), load: (values.sum / values.size).round(2) }
      end
      {
        name: node[:name],
        short_name: node[:name].sub('172.16.50.', ''),
        current_load: node[:load].to_f,
        color: colors[idx % colors.length],
        points: points
      }
    end
  rescue StandardError => e
    Rails.logger.warn("cluster_node_load_series failed: #{e.class}: #{e.message}")
    []
  end

  def historical_stats
    Rails.cache.fetch('ood_cluster_history_stats_v2', expires_in: 5.minutes) do
      now = Time.now
      today_start = Time.local(now.year, now.month, now.day)
      monday = now.to_date - ((now.wday - 1) % 7)
      week_start = Time.local(monday.year, monday.month, monday.day)
      month_start = Time.local(now.year, now.month, 1)

      counts = Hash.new(0)
      user_counts = Hash.new(0)
      total = today = week = month = 0

      out, status = Open3.capture2('sacct', '-a', '-X', '-n', '-P', '-o', 'JobID,User,Submit,NodeList')
      if status.success?
        out.each_line do |line|
          _id, user, submit, list = line.strip.split('|')
          next if user.blank?

          total += 1
          user_counts[user] += 1
          begin
            submitted = Time.parse(submit)
            today += 1 if submitted >= today_start
            week += 1 if submitted >= week_start
            month += 1 if submitted >= month_start
          rescue ArgumentError, TypeError
            # ignore rows without a parseable submit time
          end
          expand_node_list(list).each { |n| counts[n] += 1 }
        end
      end

      { node_counts: counts, user_counts: user_counts, total: total,
        today: today, week: week, month: month }
    end
  end

  def expand_node_list(list)
    list.to_s.split(',').flat_map do |part|
      part = part.strip
      next [] if part.empty?

      if part =~ /\A(.*?)\[([^\]]+)\]\z/
        prefix = Regexp.last_match(1)
        ranges = Regexp.last_match(2)
        ranges.split(',').flat_map do |r|
          if r =~ /\A(\d+)-(\d+)\z/
            (Regexp.last_match(1).to_i..Regexp.last_match(2).to_i).map { |i| "#{prefix}#{i}" }
          else
            ["#{prefix}#{r}"]
          end
        end
      else
        [part]
      end
    end
  end
end
