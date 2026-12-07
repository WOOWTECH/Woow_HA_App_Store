#!/usr/bin/bashio
# Disposable CI container only; never touches /data or production startup.
bashio::cache.flush 'addons.self.options.config'
