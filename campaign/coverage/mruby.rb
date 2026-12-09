# The mruby build configuration of the coverage builds (see doc/coverage.md).
# It loads the default configuration of mruby (build_config/default.rb),
# which the campaign build and the status harness use. Then it opens the
# same build ("host") again and makes only two changes:
#
# - COV_GEMS_OFF is a list of gems that the build leaves out. The proof file
#   campaign/coverage/proofs/mruby.txt gives them (--without-gem=NAME). For
#   each gem, the build writes the line "--without-gem=NAME" to its log. A
#   gem that is not in the build is an error.
# - The library is a thin archive. Its members have their full paths, so
#   the linker output names the folder of each object. Two gems can have a
#   source file with the same name.
load File.join(MRUBY_ROOT, 'build_config', 'default.rb')

MRuby::Build.new do |conf|
  conf.archiver.archive_options = 'rcsT %{outfile} %{objs}'
  gems = conf.gems.instance_variable_get(:@ary)
  ENV.fetch('COV_GEMS_OFF', '').split.each do |name|
    raise "the build has no gem #{name}" unless gems.any? { |gem| File.basename(gem.dir) == name }
    gems.reject! { |gem| File.basename(gem.dir) == name }
    puts "--without-gem=#{name}"
  end
end
